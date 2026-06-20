"""Imprime el texto EXACTO de los combobox de PJUD (cortes / tribunales).

Uso:
  python manage.py pjud_options                      # lista las cortes
  python manage.py pjud_options --corte "C.A. de Santiago"   # + tribunales de esa corte
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Lista las opciones reales de los combobox de PJUD (Civil)."

    def add_arguments(self, parser):
        parser.add_argument("--corte", default=None, help="Texto de la corte para listar sus tribunales")
        parser.add_argument("--headful", action="store_true")

    def handle(self, *args, **o):
        from apps.scraping.civil import CivilScraper

        data = CivilScraper(headless=not o["headful"]).list_options(corte=o["corte"])
        self.stdout.write(self.style.SUCCESS("CORTES (copia el texto EXACTO):"))
        for c in data["cortes"]:
            self.stdout.write(f"  {c}")
        if o["corte"]:
            self.stdout.write(self.style.SUCCESS(f"\nTRIBUNALES de '{o['corte']}':"))
            for t in data["tribunales"]:
                self.stdout.write(f"  {t}")
