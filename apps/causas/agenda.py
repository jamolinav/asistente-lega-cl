"""Agenda de fechas importantes por usuario.

- `sync_agenda_for_causa`: crea/actualiza eventos AUTO para los seguidores con agenda
  activa, a partir de las FechaRelevante FUTURAS (respeta su filtro de tipos).
- `enviar_avisos`: scheduler (cron) que avisa por correo con la anticipación configurada,
  cobrando `agenda_reminder` solo al ENVIAR. Marca cada umbral de días como avisado.
"""
from __future__ import annotations

import logging

from django.utils import timezone

logger = logging.getLogger("agenda")


def _hoy():
    return timezone.localdate()


def sync_agenda_for_causa(causa) -> int:
    """Genera eventos de agenda (origen auto) para los seguidores que la tengan activa.
    Idempotente. Devuelve cuántos eventos nuevos creó."""
    from apps.causas.models import AgendaConfig, EventoAgenda, FechaRelevante

    hoy = _hoy()
    futuras = list(FechaRelevante.objects.filter(causa=causa, fecha__gte=hoy))
    if not futuras:
        return 0
    configs = list(AgendaConfig.objects.filter(user__in=causa.usuarios.all(), enabled=True))
    if not configs:
        return 0
    nuevos = 0
    for cfg in configs:
        for fr in futuras:
            if not cfg.incluye_tipo(fr.tipo):
                continue
            obj, created = EventoAgenda.objects.get_or_create(
                user_id=cfg.user_id, causa=causa, fecha=fr.fecha, tipo=fr.tipo,
                origen=EventoAgenda.Origen.AUTO,
                defaults={"titulo": (fr.fecha_texto or fr.tipo)[:200],
                          "descripcion": fr.contexto, "fecha_relevante": fr})
            if created:
                nuevos += 1
            elif obj.fecha_relevante_id is None:  # re-scrape recreó la FechaRelevante
                obj.fecha_relevante = fr
                if not obj.descripcion:
                    obj.descripcion = fr.contexto
                obj.save(update_fields=["fecha_relevante", "descripcion"])
    return nuevos


def sync_agenda_for_user(user) -> int:
    """Backfill: crea los eventos automáticos del usuario a partir de las FechaRelevante
    FUTURAS de las causas que sigue. Se usa al ACTIVAR la agenda o cambiar tipos (las fechas
    ya detectadas aparecen al instante, sin re-scrapear PJUD). Idempotente; no resucita los
    eventos que el usuario borró (quedan inactivos)."""
    from apps.causas.models import AgendaConfig, EventoAgenda, FechaRelevante

    cfg = AgendaConfig.objects.filter(user=user, enabled=True).first()
    if not cfg:
        return 0
    nuevos = 0
    for fr in (FechaRelevante.objects.filter(causa__usuarios=user, fecha__gte=_hoy())
               .select_related("causa")):
        if not cfg.incluye_tipo(fr.tipo):
            continue
        obj, created = EventoAgenda.objects.get_or_create(
            user=user, causa=fr.causa, fecha=fr.fecha, tipo=fr.tipo,
            origen=EventoAgenda.Origen.AUTO,
            defaults={"titulo": (fr.fecha_texto or fr.tipo)[:200],
                      "descripcion": fr.contexto, "fecha_relevante": fr})
        if created:
            nuevos += 1
        elif obj.fecha_relevante_id is None:
            obj.fecha_relevante = fr
            obj.save(update_fields=["fecha_relevante"])
    return nuevos


def enviar_avisos(*, now=None, dry_run=False, do_email=True, do_bill=True) -> dict:
    """Envía los recordatorios de agenda que correspondan hoy. Un correo por usuario
    (agrupa sus eventos due) y un cobro por correo enviado."""
    from apps.causas.models import AgendaConfig, EventoAgenda

    hoy = (now or timezone.now()).date() if now else _hoy()
    res = {"usuarios": 0, "correos": 0, "eventos": 0, "sin_saldo": 0}

    cfg_cache = {}
    by_user = {}
    qs = (EventoAgenda.objects.filter(activo=True, fecha__gte=hoy)
          .select_related("user", "causa", "fecha_relevante").order_by("fecha"))
    for ev in qs:
        cfg = cfg_cache.get(ev.user_id)
        if cfg is None:
            cfg = AgendaConfig.objects.filter(user_id=ev.user_id, enabled=True).first() or False
            cfg_cache[ev.user_id] = cfg
        if not cfg or not cfg.notificar_email:
            continue
        dias_restantes = (ev.fecha - hoy).days
        sent = set(ev.avisos_enviados or [])
        due = [d for d in cfg.dias() if dias_restantes <= d and d not in sent]
        if not due:
            continue
        by_user.setdefault(ev.user_id, {"user": ev.user, "items": []})["items"].append(
            {"evento": ev, "due": due, "dias_restantes": dias_restantes})

    for uid, pack in by_user.items():
        user, items = pack["user"], pack["items"]
        res["eventos"] += len(items)
        if dry_run:
            res["usuarios"] += 1
            continue
        if do_bill:
            from apps.accounts.services import get_or_create_primary_org
            from apps.billing.services import InsufficientCredit, charge
            try:
                charge(get_or_create_primary_org(user), "agenda_reminder", 1, ref=f"agenda:{uid}",
                       details={"user_id": uid, "eventos": len(items)})
            except InsufficientCredit:
                res["sin_saldo"] += 1
                continue  # sin saldo → no envía ni marca; reintenta próxima corrida
        if do_email:
            try:
                _enviar_email(user, items)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[agenda] email a %s falló: %s", user.email, exc)
        for it in items:
            ev = it["evento"]
            ev.avisos_enviados = sorted(set(ev.avisos_enviados or []) | set(it["due"]))
            ev.save(update_fields=["avisos_enviados"])
        res["usuarios"] += 1
        res["correos"] += 1
    return res


def _enviar_email(user, items):
    from django.conf import settings
    from django.core.mail import EmailMultiAlternatives

    nombre = getattr(user, "full_name", "") or user.email
    base = (getattr(settings, "APP_BASE_URL", "") or "").rstrip("/")
    filas = []
    txt = [f"Hola {nombre},", "", "Tienes fechas próximas en tu agenda:", ""]
    for it in items:
        ev = it["evento"]
        dr = it["dias_restantes"]
        cuando = "hoy" if dr == 0 else ("en %d día%s" % (dr, "s" if dr != 1 else ""))
        causa_txt = ev.causa.caratulado or ev.causa.rit
        fecha_fmt = ev.fecha.strftime("%d/%m/%Y")
        txt.append(f"• {fecha_fmt} ({cuando}) — {ev.tipo}: {causa_txt} [{ev.causa.rit}]")
        if ev.descripcion:
            txt.append(f"    {ev.descripcion[:200]}")
        desc_html = ""
        if ev.descripcion:
            desc_html = "<br><span style='color:#475569;font-size:12px'>%s</span>" % ev.descripcion[:180]
        filas.append(
            f"<tr><td style='padding:8px;border-bottom:1px solid #eee'><b>{fecha_fmt}</b>"
            f"<br><span style='color:#b45309'>{cuando}</span></td>"
            f"<td style='padding:8px;border-bottom:1px solid #eee'><b>{ev.tipo.capitalize()}</b><br>"
            f"{causa_txt}<br><span style='color:#64748b;font-size:12px'>{ev.causa.rit} · {ev.causa.tribunal.nombre}</span>"
            f"{desc_html}</td></tr>")
    html = (
        "<div style='font-family:Arial,sans-serif;max-width:640px;margin:auto'>"
        "<div style='background:#4f46e5;color:#fff;padding:18px 22px;border-radius:10px 10px 0 0'>"
        "<b style='font-size:18px'>⚖️ asistente·legal — Agenda</b><br>"
        "<span style='opacity:.85'>Fechas próximas en tus causas</span></div>"
        f"<div style='border:1px solid #e2e8f0;border-top:0;padding:18px 22px;border-radius:0 0 10px 10px'>"
        f"<p>Hola <b>{nombre}</b>, tienes fechas próximas:</p>"
        f"<table style='width:100%;border-collapse:collapse'>{''.join(filas)}</table>"
        + (f"<p style='margin-top:16px'><a href='{base}/agenda/' style='background:#4f46e5;color:#fff;"
           f"padding:10px 16px;border-radius:8px;text-decoration:none'>Ver mi agenda →</a></p>" if base else "")
        + "<p style='color:#94a3b8;font-size:12px;margin-top:16px'>asistente·legal — la IA es un apoyo; "
          "verifica las fechas con la fuente oficial.</p></div></div>")
    subject = f"Agenda: {len(items)} fecha(s) próxima(s) en tus causas"
    msg = EmailMultiAlternatives(subject, "\n".join(txt), None, [user.email])
    msg.attach_alternative(html, "text/html")
    msg.send(fail_silently=True)
