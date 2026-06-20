"""Router de tiers y factory de proveedores.

El sistema decide el modelo por tarea vía tiers (Estándar/Avanzado); no se
exponen nombres de modelos al usuario final. El mapa tier→modelo vive en
settings.LLM_TIER_MODELS.
"""
from __future__ import annotations

from django.conf import settings

from .base import LLMProvider

FAST = "fast"
STANDARD = "standard"
ADVANCED = "advanced"
TIERS = (FAST, STANDARD, ADVANCED)


def resolve_model(tier: str, provider: str) -> str:
    """Devuelve el nombre de modelo para (tier, provider) según settings."""
    tier_map = settings.LLM_TIER_MODELS.get(tier) or settings.LLM_TIER_MODELS[STANDARD]
    if provider not in tier_map:
        provider = settings.LLM_DEFAULT_PROVIDER
    return tier_map[provider]


def get_provider(name: str | None = None) -> LLMProvider:
    """Factory de proveedores por nombre ('openai' | 'anthropic' | 'fake')."""
    name = (name or settings.LLM_DEFAULT_PROVIDER).lower()
    if name == "openai":
        from .providers.openai_provider import OpenAIProvider
        return OpenAIProvider()
    if name == "anthropic":
        from .providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    if name == "fake":
        from .providers.fake import FakeProvider
        return FakeProvider()
    raise ValueError(f"Proveedor LLM desconocido: {name}")
