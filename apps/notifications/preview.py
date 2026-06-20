"""Generación del correo de novedades de v2 para una causa (reutilizable por los comandos
de previsualización y de comparación v1↔v2).

Cómo se definen los "trámites nuevos" sin tener historia precargada: por FECHA. Se toman los
trámites desde una fecha de corte (`desde`, p. ej. la fecha de la última revisión de v1) o los
últimos N. Son datos reales de v2; no se inventa nada.
"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace


def _to_date(s):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime((s or "").strip()[:10], fmt).date()
        except Exception:
            pass
    return None


def generar_correo_v2(rit, *, user_email="", desde="", ultimos=5, no_ai=False):
    """Devuelve {causa, subject, text, html, n} del correo v2 de una causa, o None si no existe.
    Toma los trámites desde `desde` (dd/mm/aaaa) o los últimos `ultimos`, y corre el análisis IA."""
    from django.conf import settings
    from apps.causas.models import Causa, Historia
    from apps.notifications.digests import build_digest, build_digest_html
    from apps.notifications.models import NotificationDigestSettings

    causa = Causa.objects.filter(rit__iexact=(rit or "").strip()).first()
    if not causa:
        return None
    user = None
    if user_email:
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.filter(email=user_email.strip().lower()).first()

    tramites = list(Historia.objects.filter(cuaderno__causa=causa).order_by("-id"))
    d = _to_date(desde) if desde else None
    if d:
        sel = [h for h in tramites if (_to_date(h.fec_tramite) or datetime(1900, 1, 1).date()) >= d]
    else:
        sel = tramites[: max(1, ultimos)]

    items = []
    for h in sel:
        ai, rel = {}, "normal"
        if not no_ai:
            try:
                from apps.notifications.analysis import analyze_tramite
                ta = analyze_tramite(h)
                ai = {"resumen": ta.resumen, "relevancia": ta.relevancia,
                      "plazos": ta.plazos, "puntos_clave": ta.puntos_clave}
                rel = ta.relevancia or "normal"
            except Exception:  # noqa: BLE001
                pass
        items.append(SimpleNamespace(
            causa=causa, relevance=rel,
            payload={"tramite": h.tramite, "fec_tramite": h.fec_tramite, "folio": h.folio, "ai": ai}))

    cfg = NotificationDigestSettings.get_solo()
    if not cfg.app_base_url:
        cfg.app_base_url = getattr(settings, "APP_BASE_URL", "") or ""  # solo en memoria
    name = (user.full_name or user.email) if user else "abogado(a)"
    subject, text = build_digest(name, items, cfg)
    html = build_digest_html(name, items, cfg)
    return {"causa": causa, "subject": subject, "text": text, "html": html, "n": len(sel)}
