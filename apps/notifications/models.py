"""Notificaciones: preferencias por usuario/causa, reglas, cola de pendientes,
digests, auditoría de actualizaciones y análisis IA de trámites (§9 del diseño)."""
from django.conf import settings
from django.db import models


class CausaUserSettings(models.Model):
    class Frequency(models.TextChoices):
        DAILY = "daily", "Diaria"
        WEEKLY = "weekly", "Semanal"
        BIWEEKLY = "biweekly", "Cada 2 semanas"
        MONTHLY = "monthly", "Mensual"
        NEVER = "never", "Nunca"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="causa_settings")
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, related_name="user_settings")
    update_frequency = models.CharField(max_length=12, choices=Frequency.choices, default=Frequency.WEEKLY)
    notify_email = models.BooleanField(default=True)
    notify_whatsapp = models.BooleanField(default=False)
    # Análisis IA de cada trámite nuevo (opcional, tiene costo). Por usuario/causa.
    ai_analysis_enabled = models.BooleanField(default=False)
    # Cobro por cadencia (desacoplado del scrape físico): cuándo se cobró por última vez
    # a ESTE usuario la actualización de ESTA causa. El procesamiento puede ser compartido,
    # pero cada seguidor paga según su propia frecuencia.
    last_billed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("user", "causa")]
        verbose_name = "preferencia de causa por usuario"
        verbose_name_plural = "preferencias de causa por usuario"


class NotificationKeywordRule(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="keyword_rules")
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, null=True, blank=True,
                              related_name="keyword_rules", help_text="Vacío = todas las causas del usuario")
    keywords_urgent = models.CharField(max_length=500, blank=True)
    keywords_highlight = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("user", "causa")]
        verbose_name = "regla de palabras clave"
        verbose_name_plural = "reglas de palabras clave"

    def get_urgent(self):
        return [k.strip().lower() for k in self.keywords_urgent.split(",") if k.strip()]

    def get_highlight(self):
        return [k.strip().lower() for k in self.keywords_highlight.split(",") if k.strip()]


class PendingNotification(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Type(models.TextChoices):
        UPDATE = "update", "Actualización"
        ERROR = "error", "Error"

    class Relevance(models.TextChoices):
        NORMAL = "normal", "Estándar"
        HIGHLIGHT = "highlight", "Destacada"
        URGENT = "urgent", "Urgente"

    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        SENT = "sent", "Enviada"
        FAILED = "failed", "Fallida"

    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="pending_notifications")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pending_notifications")
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, related_name="pending_notifications")
    channel = models.CharField(max_length=12, choices=Channel.choices, default=Channel.EMAIL)
    notification_type = models.CharField(max_length=12, choices=Type.choices, default=Type.UPDATE)
    relevance = models.CharField(max_length=12, choices=Relevance.choices, default=Relevance.NORMAL)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "status"]), models.Index(fields=["status", "created_at"])]
        verbose_name = "notificación pendiente"
        verbose_name_plural = "notificaciones pendientes"


class NotificationDigestSettings(models.Model):
    singleton_key = models.CharField(max_length=20, unique=True, default="default")
    enabled = models.BooleanField(default=True)
    digest_interval_hours = models.PositiveIntegerField(default=24)
    max_tramites_per_causa = models.PositiveIntegerField(default=5)
    app_base_url = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(singleton_key="default")
        return obj


class NotificationSentLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_logs")
    channel = models.CharField(max_length=12)
    sent_at = models.DateTimeField(auto_now_add=True)
    subject = models.CharField(max_length=250, blank=True)
    message = models.TextField(blank=True)
    causas_count = models.PositiveIntegerField(default=0)
    causa_ids = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-sent_at"]
        verbose_name = "log de envío"
        verbose_name_plural = "logs de envío"


class CausaUpdateRun(models.Model):
    """Auditoría de cada intento de actualización de una causa."""
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, related_name="update_runs")
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    changes_detected = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=True)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "ejecución de actualización"
        verbose_name_plural = "ejecuciones de actualización"


class TramiteAnalysis(models.Model):
    """Análisis IA cacheado de un trámite (se calcula una vez, se reutiliza)."""
    historia = models.OneToOneField("causas.Historia", on_delete=models.CASCADE, related_name="analysis")
    resumen = models.TextField(blank=True)
    relevancia = models.CharField(max_length=12, blank=True)
    plazos = models.JSONField(default=list, blank=True)
    puntos_clave = models.JSONField(default=list, blank=True)
    modelo = models.CharField(max_length=64, blank=True)
    costo = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "análisis de trámite"
        verbose_name_plural = "análisis de trámites"
