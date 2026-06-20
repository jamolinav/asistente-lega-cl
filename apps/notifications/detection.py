"""Detección de cambios y clasificación de relevancia."""
from __future__ import annotations

import re


def _clean(v) -> str:
    return " ".join(str(v or "").strip().lower().split())


def _clean_foja(v) -> str:
    if v is None or v == "":
        return ""
    try:
        return str(int(v))
    except (ValueError, TypeError):
        return _clean(v)


def _first_date(fec: str) -> str:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", (fec or "").strip())
    return f"{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else _clean(fec)


def tramite_key(folio, etapa, fec_tramite, foja) -> tuple:
    """Clave normalizada y robusta de un trámite (tolera duplicados/typos de PJUD)."""
    return (_clean(folio), _clean(etapa), _first_date(fec_tramite), _clean_foja(foja))


def detect_new_tramites(existing: list[dict], scraped: list[dict]) -> list[dict]:
    """Devuelve los trámites de `scraped` que no están en `existing` (por clave normalizada)."""
    seen = {tramite_key(t.get("folio"), t.get("etapa"), t.get("fec_tramite"), t.get("foja")) for t in existing}
    nuevos = []
    for t in scraped:
        k = tramite_key(t.get("folio"), t.get("etapa"), t.get("fec_tramite"), t.get("foja"))
        if k not in seen:
            nuevos.append(t)
            seen.add(k)
    return nuevos


def classify_relevance(text: str, urgent: list[str], highlight: list[str]) -> str:
    low = (text or "").lower()
    if any(k in low for k in urgent):
        return "urgent"
    if any(k in low for k in highlight):
        return "highlight"
    return "normal"
