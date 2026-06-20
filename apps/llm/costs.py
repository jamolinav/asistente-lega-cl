"""Estimación del costo REAL de una llamada LLM (para medir margen, no para cobrar).

cost = input_tokens × precio_in + output_tokens × precio_out  (precios por millón de tokens,
desde settings.LLM_MODEL_PRICES). Búsqueda tolerante: prueba el modelo exacto y, si no,
por prefijo (los proveedores suelen devolver ids con sufijo de fecha/versión).
"""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings

_MILLON = Decimal("1000000")


def _price_for(model: str):
    prices = getattr(settings, "LLM_MODEL_PRICES", {}) or {}
    m = (model or "").strip()
    if not m:
        return None
    if m in prices:
        return prices[m]
    for key, val in prices.items():  # tolerante a sufijos (claude-...-20250xx)
        if m.startswith(key) or key.startswith(m):
            return val
    return None


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Costo estimado en USD (6 decimales). 0 si no conocemos el precio del modelo."""
    p = _price_for(model)
    if not p:
        return Decimal("0")
    cost = (Decimal(int(input_tokens or 0)) * Decimal(str(p["in"]))
            + Decimal(int(output_tokens or 0)) * Decimal(str(p["out"]))) / _MILLON
    return cost.quantize(Decimal("0.000001"))
