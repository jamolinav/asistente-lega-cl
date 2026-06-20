"""Tokens de API por organización para el servidor MCP (clientes externos)."""
import secrets

from django.conf import settings
from django.db import models


def _gen_token() -> str:
    return secrets.token_urlsafe(32)


class McpApiToken(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="mcp_tokens")
    name = models.CharField(max_length=100, blank=True)
    token = models.CharField(max_length=80, unique=True, default=_gen_token, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "token MCP"
        verbose_name_plural = "tokens MCP"

    def __str__(self) -> str:
        return f"{self.name or 'token'} — {self.organization}"
