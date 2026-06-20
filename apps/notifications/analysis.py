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
