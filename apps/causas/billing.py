"""Cobro del procesamiento manual de una causa (botón 'Procesar PJUD').

Vive fuera de las vistas para poder reusarse desde el worker on-premise (handler
`scrape_causa`) sin importar el módulo de vistas.
"""
from __future__ import annotations


def bill_manual_update(user, causa, *, service: str = "causa_update") -> None:
    """Cobra al usuario el procesamiento que pidió y reinicia su cadencia de cobro.

    `service` = 'causa_onboarding' (1ª vez) o 'causa_update'. Si no hay saldo o la tarifa
    es 0 (gratis hasta calibrar), no interrumpe el flujo.
    """
    from django.utils import timezone

    from apps.accounts.services import get_or_create_primary_org
    from apps.billing.services import InsufficientCredit, charge
    from apps.notifications.models import CausaUserSettings

    try:
        charge(get_or_create_primary_org(user), service, 1, ref=f"causa:{causa.id}",
               details={"user_id": user.id, "manual": True, "rit": causa.rit})
    except InsufficientCredit:
        return
    except Exception:  # noqa: BLE001
        return
    CausaUserSettings.objects.filter(user=user, causa=causa).update(last_billed_at=timezone.now())
