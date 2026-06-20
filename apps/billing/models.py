"""Créditos, tarifas y pagos (prepago por créditos a nivel organización).

Arranca gratis: regalo inicial configurable + recargas manuales del admin.
La pasarela de pago es enchufable (Payment.provider): hoy 'manual'.
"""
from django.conf import settings
from django.db import models


class BillingSettings(models.Model):
    """Configuración global de billing (singleton)."""

    singleton_key = models.CharField(max_length=20, unique=True, default="default")
    welcome_credit_enabled = models.BooleanField(default=True)
    welcome_credit_amount = models.DecimalField(max_digits=12, decimal_places=2, default=100)
    welcome_credit_currency = models.CharField(max_length=8, default="USD")
    fx_usd_clp = models.DecimalField(max_digits=12, decimal_places=4, default=950)
    require_positive_credit = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "configuración de billing"
        verbose_name_plural = "configuración de billing"

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(singleton_key="default")
        return obj

    def __str__(self) -> str:
        return "Configuración de billing"


class CreditWallet(models.Model):
    organization = models.OneToOneField("accounts.Organization", on_delete=models.CASCADE, related_name="wallet")
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=8, default="USD")
    low_balance_threshold = models.DecimalField(max_digits=12, decimal_places=2, default=5)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "monedero"
        verbose_name_plural = "monederos"

    def __str__(self) -> str:
        return f"Wallet {self.organization_id} — {self.balance} {self.currency}"


class ServiceTariff(models.Model):
    """Tarifa configurable por servicio (con defaults a calibrar)."""

    class Unit(models.TextChoices):
        PER_ANSWER = "per_answer", "por respuesta"
        PER_1K_TOKENS = "per_1k_tokens", "por 1k tokens"
        PER_CAUSA = "per_causa", "por causa"
        PER_TRAMITE = "per_tramite", "por trámite"
        PER_EMAIL = "per_email", "por correo"
        PER_MESSAGE = "per_message", "por mensaje"

    key = models.CharField(max_length=50, unique=True)
    nombre = models.CharField(max_length=120)
    unit = models.CharField(max_length=20, choices=Unit.choices, default=Unit.PER_ANSWER)
    base_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    markup_pct = models.PositiveIntegerField(default=200)
    price = models.DecimalField(
        max_digits=12, decimal_places=6, default=0,
        help_text="Precio fijo; si es 0 se deriva de base_cost*(1+markup_pct/100).",
    )
    currency = models.CharField(max_length=8, default="USD")
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "tarifa de servicio"
        verbose_name_plural = "tarifas de servicio"

    def __str__(self) -> str:
        return f"{self.nombre} ({self.key})"


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        PAID = "paid", "Pagado"
        FAILED = "failed", "Fallido"
        REFUNDED = "refunded", "Reembolsado"
        CANCELLED = "cancelled", "Cancelado"

    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=8, default="CLP")
    credits_to_grant = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    provider = models.CharField(max_length=40, blank=True, help_text="manual / flow / transbank / mercadopago")
    external_id = models.CharField(max_length=160, blank=True, db_index=True)
    checkout_url = models.CharField(max_length=2000, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "pago"
        verbose_name_plural = "pagos"

    def __str__(self) -> str:
        return f"Pago #{self.pk} {self.amount} {self.currency} ({self.status})"


class CreditTransaction(models.Model):
    class Type(models.TextChoices):
        GRANT = "grant", "Regalo / Otorgamiento"
        TOP_UP = "top_up", "Recarga"
        USAGE = "usage", "Uso"
        ADJUSTMENT = "adjustment", "Ajuste"
        REFUND = "refund", "Reembolso"

    class Direction(models.TextChoices):
        CREDIT = "credit", "Crédito"
        DEBIT = "debit", "Débito"

    wallet = models.ForeignKey(CreditWallet, on_delete=models.CASCADE, related_name="transactions")
    type = models.CharField(max_length=20, choices=Type.choices)
    direction = models.CharField(max_length=10, choices=Direction.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_before = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=8, default="USD")
    source = models.CharField(max_length=40, blank=True)
    source_ref = models.CharField(max_length=120, blank=True)
    description = models.CharField(max_length=255, blank=True)
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions")
    idempotency_key = models.CharField(max_length=120, blank=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["wallet", "created_at"])]
        verbose_name = "movimiento de crédito"
        verbose_name_plural = "movimientos de crédito"

    def __str__(self) -> str:
        sign = "+" if self.direction == self.Direction.CREDIT else "-"
        return f"{sign}{self.amount} {self.currency} ({self.type})"


class CreditUsageLog(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="usage_logs")
    usage_type = models.CharField(max_length=40, help_text="key de ServiceTariff")
    units = models.PositiveIntegerField(default=1)
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    credits_spent = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    transaction = models.ForeignKey(CreditTransaction, on_delete=models.SET_NULL, null=True, blank=True, related_name="usage_logs")
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "registro de uso de crédito"
        verbose_name_plural = "registros de uso de crédito"
