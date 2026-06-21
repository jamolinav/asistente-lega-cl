"""Conversaciones de chat: historial portátil (reproducible entre proveedores) y trazabilidad."""
from django.conf import settings
from django.db import models


class Conversation(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="conversations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    competencia = models.ForeignKey("catalog.Competencia", on_delete=models.SET_NULL, null=True, blank=True)
    causa = models.ForeignKey("causas.Causa", on_delete=models.SET_NULL, null=True, blank=True, related_name="conversations")
    title = models.CharField(max_length=200, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        verbose_name = "conversación"
        verbose_name_plural = "conversaciones"

    def __str__(self) -> str:
        return self.title or f"Conversación #{self.pk}"


class ChatMessage(models.Model):
    ROLE_CHOICES = [("user", "Usuario"), ("assistant", "Asistente"), ("tool", "Tool"), ("system", "Sistema")]

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    content = models.TextField(blank=True)
    tool_calls = models.JSONField(default=list, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=64, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = "mensaje"
        verbose_name_plural = "mensajes"

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:40]}"


class SuggestedQuestion(models.Model):
    """Preguntas sugeridas (FAQ clicable) que orientan al usuario sobre qué puede preguntar.

    Configurable desde el admin: texto, alcance (dentro de una causa / conversación general /
    ambas), orden y activación. La UI las muestra como chips que, al hacer clic, envían la pregunta.
    """

    SCOPE_CHOICES = [
        ("causa", "En una causa"),
        ("general", "Conversación general"),
        ("ambas", "Ambas"),
    ]

    text = models.CharField(max_length=200, help_text="La pregunta tal como se le muestra al usuario.")
    scope = models.CharField(
        max_length=10, choices=SCOPE_CHOICES, default="ambas",
        help_text="Dónde mostrarla: dentro de una causa, en conversación general, o en ambas.")
    order = models.PositiveIntegerField(default=0, help_text="Orden de aparición (menor primero).")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "pregunta sugerida"
        verbose_name_plural = "preguntas sugeridas"

    def __str__(self) -> str:
        return self.text


class ToolInvocation(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="tool_invocations")
    message = models.ForeignKey(ChatMessage, on_delete=models.SET_NULL, null=True, blank=True, related_name="tool_invocations")
    tool_name = models.CharField(max_length=60)
    arguments = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    ok = models.BooleanField(default=True)
    ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "invocación de tool"
        verbose_name_plural = "invocaciones de tool"

    def __str__(self) -> str:
        return f"{self.tool_name} ({'ok' if self.ok else 'error'})"
