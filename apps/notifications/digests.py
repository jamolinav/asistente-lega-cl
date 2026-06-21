"""Construcción de digests (resúmenes) anti-spam: texto plano y HTML profesional."""
from __future__ import annotations

from datetime import timedelta


def build_digest(user_name: str, pendings: list, cfg) -> tuple[str, str]:
    """Arma (asunto, cuerpo de TEXTO) agrupando las notificaciones pendientes por causa."""
    by_causa: dict = {}
    for n in pendings:
        entry = by_causa.setdefault(n.causa.id, (n.causa, []))
        entry[1].append(n)

    n_causas = len(by_causa)
    subject = f"Tienes novedades en {n_causas} causa(s)"
    lines = [f"Hola {user_name},", "", "Resumen de novedades en tus causas:", ""]
    for causa, items in by_causa.values():
        urgents = [i for i in items if i.relevance == "urgent"]
        marca = " ⚠️ URGENTE" if urgents else ""
        rit_suffix = f"  ·  RIT {causa.rit}" if causa.caratulado else ""
        lines.append(f"• {causa.caratulado or causa.rit}{rit_suffix}{marca}")
        for it in items[: cfg.max_tramites_per_causa]:
            tr = (it.payload or {}).get("tramite", "novedad")
            fec = (it.payload or {}).get("fec_tramite", "")
            lines.append(f"    - {tr} {fec}".rstrip())
            ai = (it.payload or {}).get("ai") or {}
            if ai.get("resumen"):
                lines.append(f"      IA: {ai['resumen']}")
                for p in (ai.get("plazos") or [])[:3]:
                    lines.append(f"      ⏱ {p}")
        if cfg.app_base_url:
            lines.append(f"    Ver: {cfg.app_base_url}/causas/")
        lines.append("")
    lines.append("— asistente-legal-cl (la IA es un apoyo; verifica siempre con la fuente oficial).")
    return subject, "\n".join(lines)


_REL = {  # relevancia → (etiqueta, bg, fg)
    "urgent": ("URGENTE", "#fee2e2", "#b91c1c"),
    "highlight": ("Destacada", "#fef3c7", "#b45309"),
    "normal": ("", "", ""),
}


def _esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _rel_of(items):
    if any(i.relevance == "urgent" for i in items):
        return "urgent"
    if any(i.relevance == "highlight" for i in items):
        return "highlight"
    return "normal"


def _badge(rel):
    label, bg, fg = _REL[rel]
    return (f"<span style='background:{bg};color:{fg};font-size:11px;font-weight:600;"
            f"padding:2px 9px;border-radius:999px;margin-left:8px'>{label}</span>") if label else ""


def ultimos_tramites(causa, n=5):
    """Últimos N trámites de la causa (EXISTENTES, no solo los nuevos)."""
    from apps.causas.models import Historia
    return list(Historia.objects.filter(cuaderno__causa=causa).order_by("-id")[:n]
                .values("fec_tramite", "tramite", "desc_tramite"))


def resumen_estado(user, causas_novedad=None):
    """Resumen general de las causas del usuario (total, al día, sin info) + actividad reciente."""
    from django.db.models import Max
    from apps.causas.models import Causa, EscritoPorResolver, Historia

    qs = Causa.objects.filter(usuarios=user)
    res = {"total": qs.count(),
           "al_dia": qs.filter(status="ready").count(),
           "sin_info": qs.filter(status="no_info").count(),
           "fecha_rev": qs.aggregate(m=Max("last_updated_at"))["m"]}
    if causas_novedad:
        ids = [c.id for c in causas_novedad]
        res["causas_activas"] = len(ids)
        res["tramites_act"] = Historia.objects.filter(cuaderno__causa_id__in=ids).count()
        res["escritos_act"] = EscritoPorResolver.objects.filter(causa_id__in=ids).count()
    return res


def actividad_reciente(user, days: int = 7) -> dict:
    """Reporte de actividad: causas seguidas y cuántas se revisaron por día (CausaUpdateRun)."""
    from collections import defaultdict

    from django.utils import timezone

    from apps.causas.models import Causa
    from apps.notifications.models import CausaUpdateRun

    causa_ids = list(Causa.objects.filter(usuarios=user).values_list("id", flat=True))
    out = {"seguidas": len(causa_ids), "dias": days, "revisadas": 0, "con_novedad": 0, "por_dia": []}
    if not causa_ids:
        return out
    since = timezone.now() - timedelta(days=days)
    runs = (CausaUpdateRun.objects.filter(causa_id__in=causa_ids, started_at__gte=since)
            .values("started_at", "causa_id", "changes_detected"))
    by_day, revisadas, con_novedad = defaultdict(set), set(), set()
    for r in runs:
        d = timezone.localtime(r["started_at"]).date()
        by_day[d].add(r["causa_id"])
        revisadas.add(r["causa_id"])
        if r["changes_detected"]:
            con_novedad.add(r["causa_id"])
    out["revisadas"] = len(revisadas)
    out["con_novedad"] = len(con_novedad)
    out["por_dia"] = [{"fecha": d, "n": len(ids)} for d, ids in sorted(by_day.items(), reverse=True)][:7]
    return out


def _actividad_block(act):
    """Bloque HTML del reporte de actividad (para que el usuario sepa que el sistema vigila)."""
    if not act or not act.get("seguidas"):
        return ""
    filas = "".join(
        f"<tr><td style='padding:4px 0;color:#475569'>{x['fecha'].strftime('%d/%m')}</td>"
        f"<td style='text-align:right;font-weight:600'>{x['n']} causa(s) revisada(s)</td></tr>"
        for x in act.get("por_dia", []))
    detalle = (f"<table style='width:100%;border-collapse:collapse;font-size:13px;margin-top:6px'>{filas}</table>"
               if filas else
               "<div style='color:#64748b;font-size:13px;margin-top:6px'>Sin revisiones registradas en el período.</div>")
    return (
        "<div style='border:1px solid #e2e8f0;border-radius:12px;padding:16px 18px;margin:18px 0 0;background:#f8fafc'>"
        "<div style='font-size:14px;font-weight:700;color:#0f172a;margin-bottom:4px'>Actividad de monitoreo</div>"
        f"<div style='color:#475569;font-size:13px'>Sigues <b>{act['seguidas']}</b> causa(s). "
        f"En los últimos {act['dias']} días se revisaron <b>{act['revisadas']}</b>, "
        f"con movimiento en <b>{act['con_novedad']}</b>.</div>"
        + detalle + "</div>")


def build_status_email(user_name: str, resumen, act, cfg) -> tuple[str, str, str]:
    """Correo de ESTADO (sin novedades): confirma que el sistema está vigilando. (asunto, texto, html)."""
    subject = "Tus causas al día — reporte de estado (sin novedades)"
    base = (getattr(cfg, "app_base_url", "") or "").rstrip("/")
    lines = [f"Hola {user_name},", "",
             "No hubo novedades nuevas en tus causas en este período. Te enviamos un reporte de estado "
             "para que sepas que el monitoreo está activo.", ""]
    if act and act.get("seguidas"):
        lines.append(f"Sigues {act['seguidas']} causa(s). En los últimos {act['dias']} días se revisaron "
                     f"{act['revisadas']}, con movimiento en {act['con_novedad']}.")
    for x in (act or {}).get("por_dia", []):
        lines.append(f"  - {x['fecha'].strftime('%d/%m')}: {x['n']} causa(s) revisada(s)")
    lines += ["", "— asistente-legal-cl (la IA es un apoyo; verifica siempre con la fuente oficial)."]
    boton = (f"<div style='margin-top:14px'><a href='{base}/causas/' style='display:inline-block;background:#4f46e5;"
             "color:#fff;font-size:13px;padding:9px 15px;border-radius:8px;text-decoration:none'>Ver mis causas →</a></div>"
             ) if base else ""
    html = (
        "<div style='font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#0f172a'>"
        "<div style='background:#4f46e5;color:#fff;padding:20px 22px;border-radius:12px 12px 0 0'>"
        "<div style='font-size:18px;font-weight:700'>⚖️ asistente·legal</div>"
        "<div style='opacity:.9;font-size:14px;margin-top:2px'>Reporte de estado</div></div>"
        "<div style='border:1px solid #e2e8f0;border-top:0;padding:20px 22px;border-radius:0 0 12px 12px'>"
        f"<p style='margin:0 0 6px'>Estimado/a <b>{_esc(user_name)}</b>,</p>"
        "<p style='margin:0 0 4px;color:#475569'>No hubo <b>novedades nuevas</b> en tus causas en este período. "
        "Te dejamos un reporte de estado para que sepas que el monitoreo sigue activo.</p>"
        + _resumen_block(resumen) + _actividad_block(act) + boton +
        "<p style='color:#94a3b8;font-size:12px;margin-top:18px;border-top:1px solid #f1f5f9;padding-top:12px'>"
        "Mensaje automático de asistente·legal · Puedes ajustar la frecuencia en Notificaciones.</p></div></div>")
    return subject, "\n".join(lines), html


def _quick_list(by_causa):
    """Listado rápido de causas con novedades (para escanear de un vistazo)."""
    rows = []
    for causa, items in by_causa.values():
        rows.append(
            f"<tr><td style='padding:7px 10px;border-bottom:1px solid #f1f5f9;white-space:nowrap'>"
            f"<b>{_esc(causa.rit)}</b></td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #f1f5f9'>"
            f"{_esc(causa.caratulado or '—')}{_badge(_rel_of(items))}</td></tr>")
    return (
        "<div style='font-size:13px;font-weight:700;color:#475569;margin:4px 0 8px'>Causas con novedades</div>"
        "<table style='width:100%;border-collapse:collapse;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden'>"
        "<thead><tr style='background:#f8fafc'>"
        "<th style='text-align:left;padding:7px 10px;font-size:12px;color:#64748b'>Causa</th>"
        "<th style='text-align:left;padding:7px 10px;font-size:12px;color:#64748b'>Carátula</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>")


def _ultimos_table(filas):
    if not filas:
        return ""
    trs = "".join(
        f"<tr><td style='padding:5px 8px;border-bottom:1px solid #f1f5f9;white-space:nowrap;color:#64748b'>{_esc(f.get('fec_tramite'))}</td>"
        f"<td style='padding:5px 8px;border-bottom:1px solid #f1f5f9'>{_esc(f.get('tramite'))}</td>"
        f"<td style='padding:5px 8px;border-bottom:1px solid #f1f5f9;color:#475569'>{_esc(f.get('desc_tramite'))}</td></tr>"
        for f in filas)
    return ("<div style='font-size:12px;font-weight:600;color:#64748b;margin:10px 0 4px'>Últimos trámites</div>"
            "<table style='width:100%;border-collapse:collapse;font-size:13px'>"
            f"<tbody>{trs}</tbody></table>")


def _causa_card(causa, items, cfg, ultimos):
    base = (getattr(cfg, "app_base_url", "") or "").rstrip("/")
    max_tr = getattr(cfg, "max_tramites_per_causa", 5)
    trib = getattr(getattr(causa, "tribunal", None), "nombre", "") or ""
    bloques = []
    for it in items[:max_tr]:
        p = it.payload or {}
        ai = p.get("ai") or {}
        resumen = _esc(ai.get("resumen", ""))
        plazos = "".join(f"<div style='color:#b45309;font-size:13px'>⏱ {_esc(x)}</div>"
                         for x in (ai.get("plazos") or [])[:4] if x)
        puntos = "".join(f"<li>{_esc(x)}</li>" for x in (ai.get("puntos_clave") or [])[:4] if x)
        puntos = f"<ul style='margin:6px 0 0 18px;padding:0;color:#475569;font-size:13px'>{puntos}</ul>" if puntos else ""
        reco = _esc(ai.get("recomendacion", ""))
        rol = _esc(ai.get("rol_usuario", ""))
        reco_html = (f"<div style='margin-top:8px;background:#eef2ff;border-left:3px solid #4f46e5;"
                     f"padding:8px 11px;border-radius:0 6px 6px 0;font-size:13px;color:#3730a3'>"
                     f"💡 <b>Recomendación para ti{(' como ' + rol) if rol else ''}:</b> {reco}</div>") if reco else ""
        bloques.append(
            f"<div style='border-top:1px solid #f1f5f9;padding:10px 0'>"
            f"<div style='font-weight:600;color:#0f172a'>{_esc(p.get('tramite', 'Novedad'))}"
            f"<span style='font-weight:400;color:#94a3b8;font-size:12px'> · {_esc(p.get('fec_tramite', ''))}"
            f"{(' · folio ' + _esc(p.get('folio'))) if p.get('folio') else ''}</span></div>"
            + (f"<div style='color:#334155;font-size:13px;margin-top:4px'>{resumen}</div>" if resumen else "")
            + plazos + puntos + reco_html + "</div>")
    botones = ""
    if base:
        botones = (
            "<div style='margin-top:12px'>"
            f"<a href='{base}/causas/' style='display:inline-block;border:1px solid #c7d2fe;color:#4f46e5;"
            "font-size:13px;padding:8px 14px;border-radius:8px;text-decoration:none;margin-right:8px'>Ver detalle →</a>"
            f"<a href='{base}/chat/nueva/?causa_id={causa.id}' style='display:inline-block;background:#4f46e5;"
            "color:#fff;font-size:13px;padding:8px 14px;border-radius:8px;text-decoration:none'>Consultar con IA →</a>"
            "</div>")
    return (
        f"<div style='border:1px solid #e2e8f0;border-radius:12px;padding:16px 18px;margin:0 0 14px'>"
        f"<div style='font-size:16px;font-weight:700;color:#0f172a'>{_esc(causa.caratulado or causa.rit)}{_badge(_rel_of(items))}</div>"
        f"<div style='color:#64748b;font-size:12px;margin-top:2px'>{_esc(causa.rit)}"
        f"{(' · ' + _esc(trib)) if trib else ''}</div>"
        + "".join(bloques) + _ultimos_table(ultimos.get(causa.id)) + botones + "</div>")


def _resumen_block(resumen):
    if not resumen:
        return ""
    fr = resumen.get("fecha_rev")
    fr_txt = fr.strftime("%d/%m/%Y") if fr else "—"
    act = ""
    if resumen.get("causas_activas"):
        act = ("<div style='margin-top:10px;color:#475569;font-size:13px'>"
               f"<b>Actividad reciente:</b> {resumen.get('causas_activas')} causa(s) con novedades · "
               f"{resumen.get('tramites_act', 0)} trámites registrados · "
               f"{resumen.get('escritos_act', 0)} escrito(s) por resolver.</div>")
    return (
        "<div style='border:1px solid #e2e8f0;border-radius:12px;padding:16px 18px;margin:18px 0 0;background:#f8fafc'>"
        "<div style='font-size:14px;font-weight:700;color:#0f172a;margin-bottom:8px'>Estado general de tus causas</div>"
        "<table style='width:100%;border-collapse:collapse;font-size:13px'>"
        f"<tr><td style='padding:5px 0;color:#475569'>Total registradas</td><td style='text-align:right;font-weight:600'>{resumen.get('total', 0)}</td></tr>"
        f"<tr><td style='padding:5px 0;color:#15803d'>Al día</td><td style='text-align:right;font-weight:600;color:#15803d'>{resumen.get('al_dia', 0)}</td></tr>"
        f"<tr><td style='padding:5px 0;color:#64748b'>Sin info en PJUD</td><td style='text-align:right;font-weight:600;color:#64748b'>{resumen.get('sin_info', 0)}</td></tr>"
        f"<tr><td style='padding:5px 0;color:#94a3b8'>Última revisión</td><td style='text-align:right;color:#94a3b8'>{fr_txt}</td></tr>"
        "</table>" + act + "</div>")


def build_digest_html(user_name: str, pendings: list, cfg, *, ultimos=None, resumen=None,
                      actividad=None) -> str:
    """Digest HTML profesional. `ultimos` = {causa_id: [trámites]} (últimos existentes por causa);
    `resumen` = estado general del usuario (de `resumen_estado`); `actividad` = reporte de monitoreo."""
    by_causa: dict = {}
    for n in pendings:
        by_causa.setdefault(n.causa.id, (n.causa, []))[1].append(n)
    ultimos = ultimos or {}

    cards = "".join(_causa_card(causa, items, cfg, ultimos) for causa, items in by_causa.values())
    return (
        "<div style='font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#0f172a'>"
        "<div style='background:#4f46e5;color:#fff;padding:20px 22px;border-radius:12px 12px 0 0'>"
        "<div style='font-size:18px;font-weight:700'>⚖️ asistente·legal</div>"
        "<div style='opacity:.9;font-size:14px;margin-top:2px'>Resumen de actividad judicial</div></div>"
        "<div style='border:1px solid #e2e8f0;border-top:0;padding:20px 22px;border-radius:0 0 12px 12px'>"
        f"<p style='margin:0 0 6px'>Estimado/a <b>{_esc(user_name)}</b>,</p>"
        f"<p style='margin:0 0 16px;color:#475569'>A continuación, el resumen de la actividad judicial de tus "
        f"causas. Hay novedades en <b>{len(by_causa)}</b> causa(s).</p>"
        + _quick_list(by_causa)
        + "<div style='font-size:13px;font-weight:700;color:#475569;margin:18px 0 8px'>Detalle por causa</div>"
        + cards
        + _resumen_block(resumen)
        + _actividad_block(actividad)
        + "<p style='color:#94a3b8;font-size:12px;margin-top:18px;border-top:1px solid #f1f5f9;padding-top:12px'>"
          "Mensaje automático de asistente·legal · No respondas a este correo. El análisis lo genera IA y es un "
          "apoyo, no asesoría legal: verifica siempre con la fuente oficial (PJUD).</p></div></div>")
