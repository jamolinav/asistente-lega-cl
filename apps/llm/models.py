"""Configuración LLM por organización (el sistema decide; el estudio ajusta defaults)."""
from django.db import models

from .router import ADVANCED, FAST, STANDARD


class OrgLLMConfig(models.Model):
    PROVIDER_CHOICES = [("anthropic", "Anthropic (Claude)"), ("openai", "OpenAI (GPT)")]
    TIER_CHOICES = [(FAST, "Rápido"), (STANDARD, "Estándar"), (ADVANCED, "Avanzado")]

    organization = models.OneToOneField("accounts.Organization", on_delete=models.CASCADE, related_name="llm_config")
    default_provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default="anthropic")
    default_tier = models.CharField(max_length=20, choices=TIER_CHOICES, default=STANDARD)
    allow_advanced_tier = models.BooleanField(default=True, help_text="Permitir a los miembros subir a 'Avanzado' (más costo).")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "configuración LLM"
        verbose_name_plural = "configuración LLM"

    def __str__(self) -> str:
        return f"LLM {self.organization_id}: {self.default_provider}/{self.default_tier}"
