"""Construcción de digests (resúmenes) anti-spam."""
from __future__ import annotations


def build_digest(user_name: str, pendings: list, cfg) -> tuple[str, str]:
    """Arma (asunto, cuerpo) agrupando las notificaciones pendientes por causa."""
    by_causa: dict = {}  # causa_id -> (causa, [items])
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
            lines.append(f"    Ver: {cfg.app_base_url}/causas/{causa.id}")
        lines.append("")
    lines.append("— asistente-legal-cl (la IA es un apoyo; verifica siempre con la fuente oficial).")
    return subject, "\n".join(lines)


_REL = {  # relevancia → (etiqueta, color de fondo, color de texto)
    "urgent": ("URGENTE", "#fee2e2", "#b91c1c"),
    "highlight": ("Destacado", "#fef3c7", "#b45309"),
    "normal": ("", "", ""),
}


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def build_digest_html(user_name: str, pendings: list, cfg) -> str:
    """Versión HTML PROFESIONAL del digest: tarjeta por causa, badge de relevancia,
    análisis IA (resumen + plazos + puntos clave) y CTA. `pendings` = objetos con
    .causa, .relevance y .payload (PendingNotification o equivalente)."""
    by_causa = {}
    for n in pendings:
        by_causa.setdefault(n.causa.id, (n.causa, []))[1].append(n)
    base = (getattr(cfg, "app_base_url", "") or "").rstrip("/")
    max_tr = getattr(cfg, "max_tramites_per_causa", 5)

    cards = []
    for causa, items in by_causa.values():
        rel = "urgent" if any(i.relevance == "urgent" for i in items) else (
            "highlight" if any(i.relevance == "highlight" for i in items) else "normal")
        label, bg, fg = _REL[rel]
        badge = (f"<span style='background:{bg};color:{fg};font-size:11px;font-weight:600;"
                 f"padding:2px 9px;border-radius:999px;margin-left:8px'>{label}</span>") if label else ""
        trib = getattr(getattr(causa, "tribunal", None), "nombre", "") or ""
        tramites_html = []
        for it in items[:max_tr]:
            p = it.payload or {}
            ai = p.get("ai") or {}
            resumen = _esc(ai.get("resumen", ""))
            plazos = [pl for pl in (ai.get("plazos") or []) if pl][:4]
            puntos = [pt for pt in (ai.get("puntos_clave") or []) if pt][:4]
            plazos_html = ("".join(f"<div style='color:#b45309;font-size:13px'>⏱ {_esc(x)}</div>"
                                   for x in plazos))
            puntos_html = ("<ul style='margin:6px 0 0 18px;padding:0;color:#475569;font-size:13px'>"
                           + "".join(f"<li>{_esc(x)}</li>" for x in puntos) + "</ul>") if puntos else ""
            tramites_html.append(
                f"<div style='border-top:1px solid #f1f5f9;padding:10px 0'>"
                f"<div style='font-weight:600;color:#0f172a'>{_esc(p.get('tramite', 'Novedad'))}"
                f"<span style='font-weight:400;color:#94a3b8;font-size:12px'> · {_esc(p.get('fec_tramite', ''))}"
                f"{(' · folio ' + _esc(p.get('folio'))) if p.get('folio') else ''}</span></div>"
                + (f"<div style='color:#334155;font-size:13px;margin-top:4px'>{resumen}</div>" if resumen else "")
                + plazos_html + puntos_html + "</div>")
        cta = (f"<a href='{base}/causas/' style='display:inline-block;margin-top:10px;background:#4f46e5;"
               f"color:#fff;font-size:13px;padding:8px 14px;border-radius:8px;text-decoration:none'>"
               f"Ver en asistente·legal →</a>") if base else ""
        cards.append(
            f"<div style='border:1px solid #e2e8f0;border-radius:12px;padding:16px 18px;margin:0 0 14px'>"
            f"<div style='font-size:16px;font-weight:700;color:#0f172a'>{_esc(causa.caratulado or causa.rit)}{badge}</div>"
            f"<div style='color:#64748b;font-size:12px;margin-top:2px'>{_esc(causa.rit)}"
            f"{(' · ' + _esc(trib)) if trib else ''}</div>"
            + "".join(tramites_html) + cta + "</div>")

    return (
        "<div style='font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#0f172a'>"
        "<div style='background:#4f46e5;color:#fff;padding:20px 22px;border-radius:12px 12px 0 0'>"
        "<div style='font-size:18px;font-weight:700'>⚖️ asistente·legal</div>"
        "<div style='opacity:.9;font-size:14px;margin-top:2px'>Resumen de actividad judicial</div></div>"
        "<div style='border:1px solid #e2e8f0;border-top:0;padding:20px 22px;border-radius:0 0 12px 12px'>"
        f"<p style='margin:0 0 16px'>Hola <b>{_esc(user_name)}</b>, hay novedades en "
        f"<b>{len(by_causa)}</b> causa(s):</p>"
        + "".join(cards)
        + "<p style='color:#94a3b8;font-size:12px;margin-top:18px;border-top:1px solid #f1f5f9;padding-top:12px'>"
          "El análisis lo genera IA y es un apoyo, no asesoría legal. Verifica siempre con la fuente oficial (PJUD)."
          "</p></div></div>")
