"""Cola de Jobs persistente (vive en la BD operacional en la nube).

Durabilidad sobre conexión: cada solicitud es un Job idempotente y reintentable.
El worker on-premise los toma por long polling (HTTP saliente).
"""
from django.db import models
from django.utils import timezone


class Job(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        RUNNING = "running", "En proceso"
        DONE = "done", "Completado"
        ERROR = "error", "Error"

    organization = models.ForeignKey(
        "accounts.Organization", on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs"
    )
    type = models.CharField(max_length=40, help_text="scrape_causa, ingest_rag, chat_answer, rag_query…")
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    priority = models.IntegerField(default=0, help_text="menor = más prioritario")

    result = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True)
    attempts = models.IntegerField(default=0)
    max_attempts = models.IntegerField(default=3)

    # Progreso (para el feedback en tiempo real del chat, §12)
    phase = models.CharField(max_length=40, blank=True)
    percent = models.PositiveSmallIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)

    # Reclamo / visibility timeout
    claimed_at = models.DateTimeField(null=True, blank=True)
    visibility_deadline = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=120, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["priority", "created_at", "id"]
        indexes = [models.Index(fields=["status", "priority", "created_at"])]
        verbose_name = "job"
        verbose_name_plural = "jobs"

    def __str__(self) -> str:
        return f"Job #{self.pk} {self.type} ({self.status})"


class WorkerHeartbeat(models.Model):
    """Latido del worker on-premise. Cada long-poll lo actualiza; el chat lo consulta
    para saber si on-premise está vivo (y bloquear preguntas si está caído)."""

    name = models.CharField(max_length=60, unique=True, default="default")
    last_seen = models.DateTimeField(auto_now=True)

    @classmethod
    def beat(cls, name: str = "default") -> None:
        cls.objects.update_or_create(name=name, defaults={"last_seen": timezone.now()})

    @classmethod
    def is_alive(cls, max_age_seconds: int = 120, name: str = "default") -> bool:
        hb = cls.objects.filter(name=name).first()
        return bool(hb and (timezone.now() - hb.last_seen).total_seconds() < max_age_seconds)

    def __str__(self) -> str:
        return f"Worker {self.name} @ {self.last_seen:%Y-%m-%d %H:%M:%S}"
