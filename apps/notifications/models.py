"""Notificaciones: preferencias por usuario/causa, reglas, cola de pendientes,
digests, auditoría de actualizaciones y análisis IA de trámites (§9 del diseño)."""
import datetime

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


class NotificationPreference(models.Model):
    """Preferencias GLOBALES de notificaciones de un usuario (resúmenes programados + urgentes).

    Complementa a `CausaUserSettings` (frecuencia de actualización por causa): aquí se decide
    CÓMO y CUÁNDO se le avisa al usuario (cadencia, hora, solo-novedades vs siempre-con-reporte,
    urgentes al instante, canal). Todo opcional con defaults sensatos (2x/semana, lun y jue 08:00).
    """

    class Cadence(models.TextChoices):
        OFF = "off", "Sin resúmenes programados"
        DAILY = "daily", "Diario"
        TWICE_WEEK = "twice_week", "2 veces por semana"
        WEEKLY = "weekly", "Semanal"

    class SendMode(models.TextChoices):
        ALWAYS = "always", "Enviar siempre (incluye reporte de estado)"
        ONLY_NEWS = "only_news", "Solo si hay novedades"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="notification_pref")
    enabled = models.BooleanField(default=True, help_text="Interruptor maestro de los resúmenes programados.")
    cadence = models.CharField(max_length=12, choices=Cadence.choices, default=Cadence.TWICE_WEEK)
    weekdays = models.CharField(max_length=20, default="0,3",
                                help_text="Días (0=lun … 6=dom) para 2x/semana o semanal. Default lun y jue.")
    send_time = models.TimeField(default=datetime.time(8, 0), help_text="Hora local del envío programado.")
    send_mode = models.CharField(max_length=10, choices=SendMode.choices, default=SendMode.ALWAYS)
    activity_report = models.BooleanField(
        default=True, help_text="Incluir un reporte de actividad (causas seguidas y revisadas por día).")
    urgent_immediate = models.BooleanField(
        default=True, help_text="Avisar de inmediato lo urgente, sin esperar al resumen programado.")
    channel_email = models.BooleanField(default=True)
    channel_whatsapp = models.BooleanField(default=False, help_text="Próximamente.")
    last_scheduled_sent_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "preferencia de notificaciones"
        verbose_name_plural = "preferencias de notificaciones"

    def __str__(self) -> str:
        return f"Notif. de {self.user_id} ({self.cadence})"

    @classmethod
    def get_for(cls, user):
        obj, _ = cls.objects.get_or_create(user=user)
        return obj

    def weekday_list(self) -> list[int]:
        out = []
        for x in (self.weekdays or "").split(","):
            x = x.strip()
            if x.isdigit() and 0 <= int(x) <= 6:
                out.append(int(x))
        return sorted(set(out))

    def is_due(self, now_local) -> bool:
        """¿Toca enviar el resumen programado a esta hora local (datetime aware)?"""
        if not self.enabled or self.cadence == self.Cadence.OFF:
            return False
        if now_local.time() < self.send_time:
            return False
        if self.last_scheduled_sent_at:
            from django.utils import timezone as _tz
            if _tz.localtime(self.last_scheduled_sent_at).date() >= now_local.date():
                return False  # ya se envió hoy
        wd = now_local.weekday()  # 0=lun … 6=dom
        if self.cadence == self.Cadence.DAILY:
            return True
        days = self.weekday_list()
        if self.cadence == self.Cadence.WEEKLY:
            return wd == (days[0] if days else 0)
        if self.cadence == self.Cadence.TWICE_WEEK:
            return wd in (days or [0, 3])
        return False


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
