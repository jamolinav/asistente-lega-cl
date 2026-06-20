"""Ingesta masiva de causas asistida por IA.

El usuario pega texto con sus causas; la IA (tier 'fast', económico) las estructura
como candidatos al modelo de datos. NO se guardan hasta que el usuario confirma.
"""
from __future__ import annotations

import json
import re

from apps.llm.base import Message
from apps.llm.router import get_provider, resolve_model

EXTRACT_SYSTEM = """Eres un asistente que extrae causas judiciales CIVILES de Chile desde texto libre.
Devuelve EXCLUSIVAMENTE un arreglo JSON (sin texto adicional, sin markdown).
Cada elemento: {
  "rol": <entero>, "anio": <entero>, "tipo": "<letra del libro, ej C>",
  "tribunal": "<nombre del tribunal o vacío>", "corte": "<corte o vacío>",
  "caratulado": "<carátula o vacío>", "confianza": "alta|media|baja"
}.
Reglas: si un dato falta, déjalo vacío/0 y baja la confianza. No inventes datos.
Un RIT como 'C-13703-2025' significa tipo='C', rol=13703, anio=2025.
El texto puede venir SUCIO (volcados de base de datos, comillas, comas, NULL, now(), fechas):
ignora ese ruido y extrae solo causas reales. Si no hay causas claras, devuelve []."""

MAX_CANDIDATES = 80  # tope de seguridad para no explotar la revisión


class UnmappableCausa(Exception):
    """El tribunal no calza con el catálogo oficial de PJUD → la causa NO se ingresa
    (evita crear causas que luego no se pueden scrapear)."""


def _to_int(v):
    """Convierte a entero positivo de forma tolerante (acepta '654', 654, '  C-654 ')."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v) if v > 0 else None
    if isinstance(v, str):
        m = re.search(r"\d+", v)
        if m:
            try:
                n = int(m.group(0))
                return n if n > 0 else None
            except Exception:
                return None
    return None


def _parse_json_array(text: str) -> list:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    try:
        data = json.loads(t)
        return data if isinstance(data, list) else []
    except Exception:
        m = re.search(r"\[.*\]", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return []
        return []


def extract_causa_candidates(text: str, *, provider=None, tier: str = "fast") -> list[dict]:
    """Estructura causas desde texto libre. Tolerante a texto sucio: saneo numérico,
    descarte de filas sin rol/año, y tope de candidatos."""
    provider = provider or get_provider()
    model = resolve_model(tier, provider.name)
    resp = provider.chat(
        system=EXTRACT_SYSTEM, messages=[Message(role="user", content=text)],
        tools=None, model=model, max_tokens=4096, temperature=0)
    out = []
    for c in _parse_json_array(resp.content):
        if not isinstance(c, dict):
            continue
        rol, anio = _to_int(c.get("rol")), _to_int(c.get("anio"))
        if not rol or not anio:
            continue  # fila sin RIT accionable → se descarta (basura)
        conf = str(c.get("confianza") or "media").strip().lower()
        out.append({
            "rol": rol, "anio": anio,
            "tipo": (str(c.get("tipo") or "C").strip()[:10] or "C"),
            "tribunal": str(c.get("tribunal") or "").strip()[:200],
            "corte": str(c.get("corte") or "").strip()[:200],
            "caratulado": str(c.get("caratulado") or "").strip()[:255],
            "confianza": conf if conf in ("alta", "media", "baja") else "media",
        })
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def create_causa_from_candidate(org, user, c: dict):
    from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal
    from apps.causas.models import Causa

    rol, anio = _to_int(c.get("rol")), _to_int(c.get("anio"))
    if not rol or not anio:
        raise ValueError("rol/año inválidos")  # lo salta import_confirm

    comp, _ = Competencia.objects.get_or_create(codigo="civil", defaults={"nombre": "Civil"})
    from .catalog_match import find_official_tribunal

    # Mapeo OBLIGATORIO al CATÁLOGO OFICIAL por el nombre del tribunal. La corte se DEDUCE
    # del tribunal (relación oficial), así no depende de que la IA extraiga la corte. Si el
    # tribunal NO calza con el catálogo, NO se ingresa la causa (no se crea, no se asocia):
    # mejor descartarla que tener una causa que después PJUD no reconoce.
    off_trib = find_official_tribunal(comp, c.get("tribunal") or "")
    if off_trib is None:
        raise UnmappableCausa(
            f"{(c.get('tipo') or 'C').strip() or 'C'}-{rol}-{anio}: el tribunal "
            f"«{(c.get('tribunal') or '').strip() or '—'}» no coincide con el catálogo oficial de PJUD")
    corte, trib = off_trib.corte, off_trib
    tipo = (c.get("tipo") or "C").strip() or "C"
    libro, _ = LibroTipo.objects.get_or_create(competencia=comp, pjud_value=tipo, defaults={"nombre": tipo})
    # Causa GLOBAL: si ya existe, no se duplica → el usuario queda como seguidor.
    causa, _ = Causa.objects.get_or_create(
        competencia=comp, corte=corte, tribunal=trib, libro_tipo=libro,
        rol=int(c["rol"]), anio=int(c["anio"]),
        defaults={"caratulado": (c.get("caratulado") or "")[:255], "status": "new",
                  "organization": org, "created_by": user})
    from .follow import follow_causa
    follow_causa(user, causa)
    return causa
