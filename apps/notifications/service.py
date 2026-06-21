"""Servicio de notificaciones: registrar cambios y enviar digests por correo."""
from __future__ import annotations

from datetime import timedelta

from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone

from .detection import classify_relevance
from .digests import build_digest, build_digest_html, resumen_estado, ultimos_tramites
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


def _send_email(user, subject, text, html) -> bool:
    from django.core.mail import EmailMultiAlternatives
    if not user.email:
        return False
    try:
        msg = EmailMultiAlternatives(subject, text, None, [user.email])
        if html:
            msg.attach_alternative(html, "text/html")
        msg.send(fail_silently=False)
        return True
    except Exception:  # noqa: BLE001
        return False


def _org_of(user):
    from apps.accounts.services import get_or_create_primary_org
    return get_or_create_primary_org(user)


def _can_send(user, service_key) -> bool:
    from apps.billing.services import can_afford
    return can_afford(_org_of(user), service_key, 1)


def _charge_notif(user, service_key, *, ref="", details=None) -> None:
    from apps.billing.services import InsufficientCredit, charge
    try:
        charge(_org_of(user), service_key, 1, ref=ref, details=details or {})
    except InsufficientCredit:
        pass


def flush_urgent_notifications() -> int:
    """Envía de INMEDIATO los avisos urgentes pendientes, por usuario (quien activó urgent_immediate).

    Default sin preferencias: urgentes inmediatos ON. Devuelve nº de correos enviados.
    """
    from .models import NotificationPreference

    cfg = NotificationDigestSettings.get_solo()
    if not cfg.enabled:
        return 0
    sent = 0
    uids = (PendingNotification.objects.filter(status="pending", channel="email", relevance="urgent")
            .values_list("user", flat=True).distinct())
    for uid in list(uids):
        pref = NotificationPreference.objects.filter(user_id=uid).first()
        if pref and not (pref.enabled and pref.urgent_immediate):
            continue  # optó por recibir lo urgente dentro del resumen programado
        pend = list(PendingNotification.objects.filter(
            status="pending", channel="email", user_id=uid, relevance="urgent").select_related("causa", "user"))
        if not pend:
            continue
        user = pend[0].user
        if not _can_send(user, "notification_urgent"):
            continue
        causas = list({p.causa for p in pend})
        ultimos = {c.id: ultimos_tramites(c) for c in causas}
        resumen = resumen_estado(user, causas)
        _subj, body = build_digest(user.full_name or user.email, pend, cfg)
        subject = "⚠️ Urgente: novedad en tus causas"
        html = build_digest_html(user.full_name or user.email, pend, cfg, ultimos=ultimos, resumen=resumen)
        if not _send_email(user, subject, body, html):
            continue
        PendingNotification.objects.filter(id__in=[p.id for p in pend]).update(status="sent", sent_at=timezone.now())
        NotificationSentLog.objects.create(
            user=user, channel="email", subject=subject, message=body,
            causas_count=len({p.causa_id for p in pend}), causa_ids=sorted({p.causa.rit for p in pend}))
        _charge_notif(user, "notification_urgent", ref="urgent", details={"causas": len(causas)})
        sent += 1
    return sent


def send_scheduled_digests(now_local=None) -> int:
    """Resumen programado por usuario según su cadencia/hora/modo (solo-novedades vs siempre)."""
    from django.contrib.auth import get_user_model

    from apps.causas.models import Causa

    from .digests import actividad_reciente, build_status_email
    from .models import NotificationPreference

    cfg = NotificationDigestSettings.get_solo()
    if not cfg.enabled:
        return 0
    now_local = now_local or timezone.localtime(timezone.now())
    uids = set(PendingNotification.objects.filter(status="pending", channel="email")
               .values_list("user", flat=True))
    uids |= set(Causa.objects.filter(usuarios__isnull=False).values_list("usuarios", flat=True))
    sent = 0
    for uid in uids:
        if uid is None:
            continue
        pref, _ = NotificationPreference.objects.get_or_create(user_id=uid)
        if not pref.is_due(now_local):
            continue
        pend = list(PendingNotification.objects.filter(
            status="pending", channel="email", user_id=uid).select_related("causa", "user"))
        has_news = bool(pend)
        if pref.send_mode == NotificationPreference.SendMode.ONLY_NEWS and not has_news:
            continue  # nada que enviar y no quiere reporte de estado
        if pend:
            user = pend[0].user
        else:
            user = get_user_model().objects.filter(id=uid).first()
        if user is None or not user.email:
            continue
        if not _can_send(user, "notification_digest"):
            continue
        act = actividad_reciente(user) if pref.activity_report else None
        if has_news:
            causas = list({p.causa for p in pend})
            ultimos = {c.id: ultimos_tramites(c) for c in causas}
            resumen = resumen_estado(user, causas)
            subject, body = build_digest(user.full_name or user.email, pend, cfg)
            html = build_digest_html(user.full_name or user.email, pend, cfg,
                                     ultimos=ultimos, resumen=resumen, actividad=act)
        else:
            resumen = resumen_estado(user)
            subject, body, html = build_status_email(user.full_name or user.email, resumen, act, cfg)
        if not _send_email(user, subject, body, html):
            continue
        if pend:
            PendingNotification.objects.filter(id__in=[p.id for p in pend]).update(
                status="sent", sent_at=timezone.now())
        NotificationSentLog.objects.create(
            user=user, channel="email", subject=subject, message=body,
            causas_count=len({p.causa_id for p in pend}) if pend else 0,
            causa_ids=sorted({p.causa.rit for p in pend}) if pend else [])
        _charge_notif(user, "notification_digest", ref="digest",
                      details={"news": has_news, "causas": len({p.causa_id for p in pend}) if pend else 0})
        pref.last_scheduled_sent_at = timezone.now()
        pref.save(update_fields=["last_scheduled_sent_at"])
        sent += 1
    return sent


def send_pending_digests(now=None) -> int:
    """Entrada del cron: urgentes inmediatos + resúmenes programados por cadencia de cada usuario."""
    now_local = timezone.localtime(now) if now else timezone.localtime(timezone.now())
    return flush_urgent_notifications() + send_scheduled_digests(now_local)
