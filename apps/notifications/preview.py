"""Generación del correo de novedades de v2 para una o varias causas (reutilizable por los
comandos de previsualización y de comparación v1↔v2).

Cómo se definen los "trámites nuevos" sin tener historia precargada: por FECHA. Se toman los
trámites desde una fecha de corte (`desde`, p. ej. la fecha de la última revisión de v1) o los
últimos N. Son datos reales de v2; no se inventa nada.

Nota: un digest agrupa VARIAS causas en un mismo correo (igual que v1), por eso el núcleo
trabaja con una lista de RITs.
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


def _items_for_causa(causa, desde, ultimos, no_ai, user=None):
    from apps.causas.models import Historia

    tramites = list(Historia.objects.filter(cuaderno__causa=causa).order_by("-id"))
    d = _to_date(desde) if desde else None
    if d:
        sel = [h for h in tramites if (_to_date(h.fec_tramite) or datetime(1900, 1, 1).date()) >= d]
    else:
        sel = tramites[: max(1, ultimos)]

    user_rol = None
    if user and not no_ai:
        try:
            from apps.causas.litigantes import identificar_rol
            user_rol = identificar_rol(user, causa)
        except Exception:  # noqa: BLE001
            user_rol = None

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
                if user_rol and rel in ("highlight", "urgent"):
                    from apps.notifications.analysis import recomendacion_dirigida
                    reco, _c = recomendacion_dirigida(h, user_rol["rol"], ai)
                    if reco:
                        ai["recomendacion"] = reco
                        ai["rol_usuario"] = user_rol["rol"]
            except Exception:  # noqa: BLE001
                pass
        items.append(SimpleNamespace(
            causa=causa, relevance=rel,
            payload={"tramite": h.tramite, "fec_tramite": h.fec_tramite, "folio": h.folio, "ai": ai}))
    return items


def generar_correo_v2_multi(rits, *, user_email="", desde="", ultimos=5, no_ai=False):
    """Digest v2 que cubre VARIAS causas (como el de v1). Devuelve {causas, subject, text, html, n}
    o None si ninguna existe en v2."""
    from django.conf import settings
    from apps.causas.models import Causa
    from apps.notifications.digests import (build_digest, build_digest_html,
                                            resumen_estado, ultimos_tramites)
    from apps.notifications.models import NotificationDigestSettings

    user = None
    if user_email:
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.filter(email=user_email.strip().lower()).first()

    causas, items = [], []
    for rit in rits:
        causa = Causa.objects.filter(rit__iexact=(rit or "").strip()).first()
        if not causa:
            continue
        causas.append(causa)
        items += _items_for_causa(causa, desde, ultimos, no_ai, user=user)
    if not causas:
        return None

    cfg = NotificationDigestSettings.get_solo()
    if not cfg.app_base_url:
        cfg.app_base_url = getattr(settings, "APP_BASE_URL", "") or ""  # solo en memoria
    name = (user.full_name or user.email) if user else "abogado(a)"
    ultimos = {c.id: ultimos_tramites(c) for c in causas}
    resumen = resumen_estado(user, causas) if user else None
    subject, text = build_digest(name, items, cfg)
    html = build_digest_html(name, items, cfg, ultimos=ultimos, resumen=resumen)
    return {"causas": causas, "subject": subject, "text": text, "html": html, "n": len(items)}


def generar_correo_v2(rit, *, user_email="", desde="", ultimos=5, no_ai=False):
    """Versión de una sola causa (devuelve además `causa` para los comandos que la usan)."""
    res = generar_correo_v2_multi([rit], user_email=user_email, desde=desde, ultimos=ultimos, no_ai=no_ai)
    if res is None:
        return None
    res["causa"] = res["causas"][0]
    return res
