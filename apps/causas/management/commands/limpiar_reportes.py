"""Elimina los archivos de REPORTE/REVISIÓN generados por los comandos (auditorías CSV,
comparaciones y previsualizaciones de correo HTML) para que no queden como basura.

Por defecto solo MUESTRA lo que borraría (dry-run). Agrega --si para borrar de verdad.

Uso:
  python manage.py limpiar_reportes                 # muestra qué borraría
  python manage.py limpiar_reportes --si            # borra los archivos de reporte
  python manage.py limpiar_reportes --si --runs 90  # además, borra registros de revisión > 90 días
"""
import glob
import os

from django.conf import settings
from django.core.management.base import BaseCommand

# Patrones de archivos que generan los comandos (en la raíz del proyecto y en reportes/).
PATTERNS = [
    "auditoria*.csv", "comparacion*.html", "comparacion_correo*.html",
    "correo*.html", "*_correo*.html",
    "reportes/*.html", "reportes/*.csv",
]


class Command(BaseCommand):
    help = "Borra archivos de reporte/revisión generados por los comandos (CSV/HTML)."

    def add_arguments(self, parser):
        parser.add_argument("--si", action="store_true", help="Borra de verdad (sin esto, solo previsualiza).")
        parser.add_argument("--runs", type=int, default=0,
                            help="Además, elimina los registros de revisión (CausaUpdateRun) de más de N días.")

    def handle(self, *args, **o):
        base = str(settings.BASE_DIR)
        found = sorted({p for pat in PATTERNS for p in glob.glob(os.path.join(base, pat))})

        if found:
            self.stdout.write(f"Archivos de reporte encontrados: {len(found)}")
            for f in found:
                rel = os.path.relpath(f, base)
                if o["si"]:
                    try:
                        size = os.path.getsize(f)
                        os.remove(f)
                        self.stdout.write(self.style.SUCCESS(f"  borrado: {rel} ({size} bytes)"))
                    except Exception as exc:  # noqa: BLE001
                        self.stdout.write(self.style.WARNING(f"  no pude borrar {rel}: {exc}"))
                else:
                    self.stdout.write(f"  [dry] {rel} ({os.path.getsize(f)} bytes)")
        else:
            self.stdout.write("No hay archivos de reporte para limpiar.")

        if o["runs"]:
            from datetime import timedelta
            from django.utils import timezone
            from apps.notifications.models import CausaUpdateRun
            qs = CausaUpdateRun.objects.filter(started_at__lt=timezone.now() - timedelta(days=o["runs"]))
            n = qs.count()
            if o["si"]:
                qs.delete()
                self.stdout.write(self.style.SUCCESS(f"Revisiones (CausaUpdateRun) > {o['runs']}d eliminadas: {n}"))
            else:
                self.stdout.write(f"  [dry] {n} revisión(es) (CausaUpdateRun) de más de {o['runs']} días")

        if not o["si"]:
            self.stdout.write(self.style.WARNING("Previsualización (no se borró nada). Agrega --si para borrar."))
