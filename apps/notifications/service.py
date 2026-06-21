"""Servicio de notificaciones: registrar cambios y enviar digests por correo."""
from __future__ import annotations

from datetime import timedelta

from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone

from .detection import classify_relevance
from .digests import build_digest, build_digest_html
from .models import (
    NotificationDigestSettings, NotificationKeywordRule, NotificationSentLog, PendingNotification,
)


def record_changes(causa, new_tramites: list[dict]) -> int:
    """Crea PendingNotification por cada usuario que sigue la causa y cada trámite nuevo.

    Si el usuario activó el análisis IA para la causa, genera (y cachea) el análisis del
    trámite, lo cobra a su organización y adjunta el resumen a la notificación; la IA
    también refina la relevancia (normal/highlight/urgent).
    """
    if not new_tramites:
        return 0
    from apps.accounts.services import get_or_create_primary_org
    from apps.causas.models import Historia
    from apps.notifications.analysis import analyze_tramite
    from apps.notifications.models import CausaUserSettings

    created = 0
    for user in causa.usuarios.all():
        rule = (
            NotificationKeywordRule.objects.filter(user=user, is_active=True)
            .filter(Q(causa=causa) | Q(causa__isnull=True))
            .order_by("causa").first()
        )
        urgent = rule.get_urgent() if rule else []
        highlight = rule.get_highlight() if rule else []
        cus = CausaUserSettings.objects.filter(user=user, causa=causa).first()
        ai_on = bool(cus and cus.ai_analysis_enabled)
        user_org = get_or_create_primary_org(user)
        # Posición procesal del usuario en la causa (para la recomendación dirigida).
        user_rol = None
        if ai_on:
            try:
                from apps.causas.litigantes import identificar_rol
                user_rol = identificar_rol(user, causa)
            except Exception:  # noqa: BLE001
                user_rol = None
        for tr in new_tramites:
            text = f"{tr.get('tramite', '')} {tr.get('desc_tramite', '')}"
            relevance = classify_relevance(text, urgent, highlight)
            ai_payload = {}
            if ai_on:
                historia = Historia.objects.filter(
                    cuaderno__causa=causa, folio=tr.get("folio", ""),
                    tramite=tr.get("tramite", ""), fec_tramite=tr.get("fec_tramite", "")).first()
                if historia:
                    try:
                        from decimal import Decimal
                        ta = analyze_tramite(historia)  # computa/cachea (no cobra)
                        ai_payload = {"resumen": ta.resumen, "relevancia": ta.relevancia,
                                      "plazos": ta.plazos, "puntos_clave": ta.puntos_clave}
                        relevance = ta.relevancia  # la IA refina la relevancia
                        # Capa POR-USUARIO: recomendación dirigida según su rol, solo si es relevante.
                        reco_cost = Decimal("0")
                        if user_rol and relevance in ("highlight", "urgent"):
                            try:
                                from apps.notifications.analysis import recomendacion_dirigida
                                reco, reco_cost = recomendacion_dirigida(historia, user_rol["rol"], ai_payload)
                                if reco:
                                    ai_payload["recomendacion"] = reco
                                    ai_payload["rol_usuario"] = user_rol["rol"]
                            except Exception:  # noqa: BLE001
                                pass
                        # cobro POR USUARIO; costo IA = análisis (solo la llamada que computó) + reco del usuario.
                        from apps.billing.services import InsufficientCredit, charge
                        est = (getattr(ta, "call_cost", None) or Decimal("0")) + (reco_cost or Decimal("0"))
                        try:
                            charge(user_org, "tramite_ai_analysis", 1, ref=f"historia:{historia.id}",
                                   details={"causa_id": causa.id, "rit": causa.rit}, estimated_cost=est)
                        except InsufficientCredit:
                            pass
                    except Exception:  # noqa: BLE001
                        pass
            PendingNotification.objects.create(
                organization=user_org, user=user, causa=causa, channel="email",
                relevance=relevance,
                payload={"tramite": tr.get("tramite", ""), "fec_tramite": tr.get("fec_tramite", ""),
                         "folio": tr.get("folio", ""), "ai": ai_payload})
            created += 1
    return created


def send_pending_digests() -> int:
    """Envía un digest por usuario/canal respetando el intervalo (urgentes lo rompen)."""
    cfg = NotificationDigestSettings.get_solo()
    if not cfg.enabled:
        return 0
    sent = 0
    user_ids = (PendingNotification.objects.filter(status="pending", channel="email")
                .values_list("user", flat=True).distinct())
    for uid in list(user_ids):
        pend = list(PendingNotification.objects.filter(status="pending", channel="email", user_id=uid)
                    .select_related("causa", "user"))
        if not pend:
            continue
        user = pend[0].user
        last = NotificationSentLog.objects.filter(user=user, channel="email").order_by("-sent_at").first()
        has_urgent = any(p.relevance == "urgent" for p in pend)
        if last and not has_urgent and (timezone.now() - last.sent_at) < timedelta(hours=cfg.digest_interval_hours):
            continue
        from .digests import resumen_estado, ultimos_tramites
        causas_nov = list({p.causa for p in pend})
        ultimos = {c.id: ultimos_tramites(c) for c in causas_nov}
        resumen = resumen_estado(user, causas_nov)
        subject, body = build_digest(user.full_name or user.email, pend, cfg)
        html = build_digest_html(user.full_name or user.email, pend, cfg, ultimos=ultimos, resumen=resumen)
        try:
            from django.core.mail import EmailMultiAlternatives
            msg = EmailMultiAlternatives(subject, body, None, [user.email])
            msg.attach_alternative(html, "text/html")
            msg.send(fail_silently=False)
        except Exception:
            continue
        PendingNotification.objects.filter(id__in=[p.id for p in pend]).update(status="sent", sent_at=timezone.now())
        NotificationSentLog.objects.create(
            user=user, channel="email", subject=subject, message=body,
            causas_count=len({p.causa_id for p in pend}), causa_ids=sorted({p.causa.rit for p in pend}))
        sent += 1
    return sent
