"""Servicio de billing: wallet, regalo inicial, cotización y cobro atómico.

Si un servicio no tiene tarifa configurada, es gratis (cost 0) → no rompe nada
mientras no se calibren precios.
"""
from __future__ import annotations

import math
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from .models import BillingSettings, CreditTransaction, CreditUsageLog, CreditWallet, ServiceTariff


class InsufficientCredit(Exception):
    pass


def get_or_create_wallet(organization) -> CreditWallet:
    wallet, _ = CreditWallet.objects.get_or_create(
        organization=organization,
        defaults={"currency": getattr(settings, "WELCOME_CREDIT_CURRENCY", "USD")},
    )
    return wallet


def apply_welcome_credit(organization) -> CreditWallet:
    """Otorga el crédito de regalo UNA sola vez por organización (idempotente)."""
    wallet = get_or_create_wallet(organization)
    cfg = BillingSettings.get_solo()
    if not cfg.welcome_credit_enabled:
        return wallet
    already = wallet.transactions.filter(type=CreditTransaction.Type.GRANT, source="welcome").exists()
    if already:
        return wallet
    grant(organization, Decimal(cfg.welcome_credit_amount), type=CreditTransaction.Type.GRANT,
          source="welcome", description="Crédito de bienvenida")
    return wallet


def _tariff(service_key: str) -> ServiceTariff | None:
    return ServiceTariff.objects.filter(key=service_key, is_active=True).first()


def _unit_price(tariff: ServiceTariff) -> Decimal:
    if tariff.price and tariff.price > 0:
        return Decimal(tariff.price)
    return Decimal(tariff.base_cost) * (Decimal(1) + Decimal(tariff.markup_pct) / Decimal(100))


def quote(service_key: str, units: int = 1, *, tokens: int | None = None) -> Decimal:
    tariff = _tariff(service_key)
    if tariff is None:
        return Decimal("0")
    if tariff.unit == ServiceTariff.Unit.PER_1K_TOKENS and tokens is not None:
        units = max(1, math.ceil(tokens / 1000))
    return (_unit_price(tariff) * Decimal(units)).quantize(Decimal("0.01"))


def can_afford(organization, service_key: str, units: int = 1) -> bool:
    cfg = BillingSettings.get_solo()
    if not cfg.require_positive_credit:
        return True
    price = quote(service_key, units)
    if price <= 0:
        return True
    wallet = get_or_create_wallet(organization)
    return wallet.balance >= price


@transaction.atomic
def grant(organization, amount: Decimal, *, type=CreditTransaction.Type.TOP_UP, source="manual",
          description="", created_by=None, payment=None) -> CreditTransaction:
    wallet = get_or_create_wallet(organization)
    before = wallet.balance
    wallet.balance = before + Decimal(amount)
    wallet.save(update_fields=["balance", "updated_at"])
    return CreditTransaction.objects.create(
        wallet=wallet, type=type, direction=CreditTransaction.Direction.CREDIT,
        amount=Decimal(amount), balance_before=before, balance_after=wallet.balance,
        currency=wallet.currency, source=source, description=description,
        created_by=created_by, payment=payment,
    )


@transaction.atomic
def charge(organization, service_key: str, units: int = 1, *, tokens: int | None = None,
           ref: str = "", details: dict | None = None, estimated_cost=None) -> CreditTransaction | None:
    """Cobra `service_key` (debita del wallet). `estimated_cost` = costo REAL aproximado de
    la operación (ej. tokens×precio de IA); se guarda en CreditUsageLog para medir margen.
    NO afecta el monto cobrado (eso lo define la tarifa)."""
    from decimal import Decimal as _D
    est = _D(str(estimated_cost)) if estimated_cost is not None else _D("0")
    price = quote(service_key, units, tokens=tokens)
    if price <= 0:
        # Tarifa en 0 (gratis hasta calibrar precios): registra el USO para visibilidad,
        # sin debitar saldo. Así "¿En qué se gastó?" muestra la actividad aunque sea $0.
        CreditUsageLog.objects.create(
            organization=organization, usage_type=service_key, units=units,
            credits_spent=0, estimated_cost=est, details={**(details or {}), "ref": ref, "free": True})
        return None
    wallet = get_or_create_wallet(organization)
    cfg = BillingSettings.get_solo()
    if cfg.require_positive_credit and wallet.balance < price:
        raise InsufficientCredit(f"Saldo insuficiente para {service_key}")
    before = wallet.balance
    wallet.balance = before - price
    wallet.save(update_fields=["balance", "updated_at"])
    tx = CreditTransaction.objects.create(
        wallet=wallet, type=CreditTransaction.Type.USAGE, direction=CreditTransaction.Direction.DEBIT,
        amount=price, balance_before=before, balance_after=wallet.balance,
        currency=wallet.currency, source=service_key, source_ref=ref,
        description=f"Uso: {service_key}",
    )
    CreditUsageLog.objects.create(
        organization=organization, usage_type=service_key, units=units,
        credits_spent=price, estimated_cost=est, transaction=tx, details=details or {},
    )
    return tx
