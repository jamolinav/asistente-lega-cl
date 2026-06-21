"""Análisis IA de un trámite (opcional, configurable, con costo).

Genera un resumen + relevancia + plazos + puntos clave de un trámite y lo CACHEA
(`TramiteAnalysis`, OneToOne con la Historia) para reutilizarlo. Cobra
`tramite_ai_analysis` a la organización indicada. Usa el tier económico ('fast').
"""
from __future__ import annotations

import json
import re

from apps.llm.base import Message
from apps.llm.router import get_provider, resolve_model

ANALYZE_SYSTEM = """Eres un asistente jurídico chileno (causas civiles). Analiza UN trámite del
historial de una causa y responde EXCLUSIVAMENTE con un objeto JSON (sin markdown, sin texto extra):
{
  "resumen": "<2-3 frases en español claro: qué significa este trámite para la causa>",
  "relevancia": "normal | highlight | urgent",
  "plazos": ["<plazo o fecha relevante en lenguaje natural>", ...],
  "puntos_clave": ["<punto accionable>", ...]
}
Reglas: 'urgent' solo si hay un plazo perentorio o acción inmediata del abogado;
'highlight' si es relevante pero sin urgencia; 'normal' para trámites de trámite. No inventes plazos."""


RECO_SYSTEM = """Eres un asistente jurídico chileno. Te doy la POSICIÓN PROCESAL del usuario en una
causa y un trámite ya resumido. Entrega UNA recomendación BREVE, concreta y accionable PARA ESA
parte: qué le conviene o debe evaluar y qué plazo lo afecta. Máximo 2 frases, directo a la acción
(no repitas el resumen). Si para esa parte no hay nada accionable, responde EXACTAMENTE: NADA.
Es un apoyo, no asesoría legal; cuando corresponda, sugiere verificar y consultar a su abogado."""


def recomendacion_dirigida(historia, rol, data, *, provider=None, tier="fast"):
    """Recomendación PERSONALIZADA según la posición procesal del usuario (rol), sobre un trámite
    ya analizado (`data` = resumen/plazos/puntos). Devuelve (texto, costo_estimado). Texto vacío
    si no hay nada accionable o falta el rol. Es por-usuario (no se cachea como el análisis base)."""
    from decimal import Decimal
    if not rol:
        return "", Decimal("0")
    provider = provider or get_provider()
    model = resolve_model(tier, provider.name)
    causa = historia.cuaderno.causa
    user_text = (
        f"Posición del usuario en la causa: {rol}.\n"
        f"Causa: {causa.caratulado or causa.rit}\n"
        f"Trámite: {historia.tramite} — {historia.desc_tramite}\n"
        f"Resumen: {data.get('resumen', '')}\n"
        f"Plazos: {', '.join(data.get('plazos') or [])}\n"
        f"Puntos clave: {', '.join(data.get('puntos_clave') or [])}"
    )
    resp = provider.chat(system=RECO_SYSTEM, messages=[Message(role="user", content=user_text)],
                         tools=None, model=model, max_tokens=200, temperature=0)
    from apps.llm.costs import estimate_cost
    cost = estimate_cost(resp.model or model, resp.usage.input_tokens, resp.usage.output_tokens)
    txt = (resp.content or "").strip()
    if not txt or txt.upper().startswith("NADA"):
        return "", cost
    return txt[:600], cost


def _parse_json_object(text: str) -> dict:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    try:
        data = json.loads(t)
        return data if isinstance(data, dict) else {}
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return {}
        return {}


def analyze_tramite(historia, *, provider=None, tier: str = "fast", force: bool = False):
    """Devuelve (creando si hace falta) el TramiteAnalysis de un trámite. Idempotente/cacheado.

    SOLO computa y cachea — NO cobra. El cobro lo hace quien lo invoca, por usuario
    (cada seguidor que activó el análisis paga el suyo aunque el cómputo esté cacheado),
    consistente con la regla de cadencia.
    """
    from decimal import Decimal
    from apps.notifications.models import TramiteAnalysis

    existing = TramiteAnalysis.objects.filter(historia=historia).first()
    if existing and not force:
        existing.call_cost = Decimal("0")  # vino de caché: esta llamada no costó IA
        return existing

    provider = provider or get_provider()
    model = resolve_model(tier, provider.name)
    causa = historia.cuaderno.causa
    user_text = (
        f"Causa: {causa.caratulado or causa.rit}\n"
        f"Trámite: {historia.tramite}\n"
        f"Descripción: {historia.desc_tramite}\n"
        f"Etapa: {historia.etapa}\n"
        f"Fecha: {historia.fec_tramite}"
    )
    resp = provider.chat(system=ANALYZE_SYSTEM, messages=[Message(role="user", content=user_text)],
                         tools=None, model=model, max_tokens=600, temperature=0)
    data = _parse_json_object(resp.content)

    rel = (data.get("relevancia") or "normal").strip().lower()
    if rel not in ("normal", "highlight", "urgent"):
        rel = "normal"
    plazos = data.get("plazos") or []
    puntos = data.get("puntos_clave") or []

    from apps.billing.services import quote
    costo = quote("tramite_ai_analysis", 1)  # costo de referencia (informativo)

    from apps.llm.costs import estimate_cost
    call_cost = estimate_cost(resp.model or model, resp.usage.input_tokens, resp.usage.output_tokens)

    ta, _ = TramiteAnalysis.objects.update_or_create(
        historia=historia,
        defaults={
            "resumen": (data.get("resumen") or "")[:2000],
            "relevancia": rel,
            "plazos": plazos if isinstance(plazos, list) else [],
            "puntos_clave": puntos if isinstance(puntos, list) else [],
            "modelo": model[:64],
            "costo": costo or 0,
        },
    )
    ta.call_cost = call_cost  # costo REAL de IA de ESTA llamada (la cacheada irá en 0)
    return ta
