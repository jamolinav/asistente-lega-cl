"""Crea/actualiza las tarifas con valores de REFERENCIA (USD, placeholders a calibrar).

Uso:
  python manage.py seed_tariffs            # crea las que falten + aplica defaults a las NO personalizadas
  python manage.py seed_tariffs --update   # fuerza TODAS a los valores de referencia (pisa personalizaciones)

Los precios son referenciales (créditos = USD). El admin puede ajustarlos en el panel
de Django (ServiceTariff) o re-ejecutando con --update.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.billing.models import ServiceTariff

U = ServiceTariff.Unit
# key, nombre, unit, precio_referencia_USD
DEFAULTS = [
    ("chat_answer",          "Respuesta del chat con IA",        U.PER_ANSWER,  Decimal("0.10")),
    ("causa_onboarding",     "Alta + indexado inicial de causa", U.PER_CAUSA,   Decimal("0.50")),
    ("causa_update",         "Actualización de causa",           U.PER_CAUSA,   Decimal("0.10")),
    ("tramite_ai_analysis",  "Análisis IA de trámite",           U.PER_TRAMITE, Decimal("0.05")),
    ("email_notification",   "Envío de digest por correo",       U.PER_EMAIL,   Decimal("0.01")),
    ("agenda_reminder",      "Aviso de agenda por correo",       U.PER_EMAIL,   Decimal("0.01")),
    ("whatsapp_notification","Notificación por WhatsApp",        U.PER_MESSAGE, Decimal("0.05")),
]


class Command(BaseCommand):
    help = "Crea/actualiza las tarifas con valores de referencia."

    def add_arguments(self, parser):
        parser.add_argument("--update", action="store_true",
                            help="Fuerza TODAS las tarifas a los valores de referencia (pisa personalizaciones).")

    def handle(self, *args, **options):
        force = options["update"]
        creadas = actualizadas = intactas = 0
        for key, nombre, unit, price in DEFAULTS:
            obj, created = ServiceTariff.objects.get_or_create(
                key=key,
                defaults={"nombre": nombre, "unit": unit, "base_cost": 0, "markup_pct": 0,
                          "price": price, "currency": "USD"},
            )
            if created:
                creadas += 1
                estado = f"creada  → {price} USD"
            elif force or (obj.price == 0 and obj.base_cost == 0):
                # fila no personalizada (o --update): aplicar el valor de referencia
                obj.nombre, obj.unit, obj.base_cost, obj.markup_pct, obj.price = nombre, unit, 0, 0, price
                obj.currency = "USD"
                obj.save()
                actualizadas += 1
                estado = f"actualizada → {price} USD"
            else:
                intactas += 1
                estado = f"intacta (personalizada: {obj.price} {obj.currency})"
            self.stdout.write(f"  {key}: {estado}")
        self.stdout.write(self.style.SUCCESS(
            f"Listo. creadas={creadas} actualizadas={actualizadas} intactas={intactas}. "
            "Ajusta los valores en el panel (ServiceTariff) cuando quieras."
        ))
