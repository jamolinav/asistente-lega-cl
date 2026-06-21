"""Siembra las tarifas de notificaciones (editables luego desde el admin).

Precios iniciales PROPUESTOS (USD por correo). Ajustables en /admin → Tarifas de servicio
o cambiando `price` a 0 para volverlas gratis mientras se calibran.
"""
from decimal import Decimal

from django.db import migrations

TARIFFS = [
    # key, nombre, price USD por correo
    ("notification_digest", "Resumen de novedades por correo", Decimal("0.02")),
    ("notification_urgent", "Aviso urgente inmediato", Decimal("0.03")),
]


def seed(apps, schema_editor):
    ServiceTariff = apps.get_model("billing", "ServiceTariff")
    for key, nombre, price in TARIFFS:
        ServiceTariff.objects.get_or_create(
            key=key,
            defaults={"nombre": nombre, "unit": "per_email", "price": price,
                      "markup_pct": 0, "currency": "USD", "is_active": True},
        )


def unseed(apps, schema_editor):
    ServiceTariff = apps.get_model("billing", "ServiceTariff")
    ServiceTariff.objects.filter(key__in=[t[0] for t in TARIFFS]).delete()


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
