"""Fusiona causas duplicadas (mismo RIT) hacia el modelo global compartido.

Normalmente lo corre la migración 0002 automáticamente; este comando permite
re-ejecutarlo a mano si hiciera falta. Idempotente.
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Deduplica causas por llave natural (modelo global compartido)."

    def handle(self, *args, **options):
        from apps.causas.dedup import dedupe_global_causas
        n = dedupe_global_causas(verbose=True)
        self.stdout.write(self.style.SUCCESS(f"Listo. Causas fusionadas/borradas: {n}"))
