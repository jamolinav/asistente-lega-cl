"""Detecta fechas de audiencia en los PDF YA DESCARGADOS de las causas, SIN re-scrapear PJUD.

Rápido (no abre navegador ni toca el portal): solo OCR + detección + recorte sobre los PDF
que la causa ya tiene en disco. Ideal para probar una causa puntual.

Uso:
  python manage.py detectar_fechas --rit C-17-2025          # una causa
  python manage.py detectar_fechas --user abogado@x.cl      # las de un usuario
  python manage.py detectar_fechas                          # todas
"""
import glob
import os

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Detecta fechas de audiencia en los PDF ya descargados (OCR + recorte), sin tocar PJUD."

    def add_arguments(self, parser):
        parser.add_argument("--rit", default="", help="RIT exacto, ej C-17-2025.")
        parser.add_argument("--user", default="", help="Email: solo causas seguidas por ese usuario.")
        parser.add_argument("--max", type=int, default=0, help="Máximo de causas (0 = sin límite).")

    def handle(self, *args, **o):
        from apps.causas.models import Causa
        from apps.scraping.service import _persist_fechas

        qs = Causa.objects.all().order_by("id")
        if o["rit"]:
            qs = qs.filter(rit__iexact=o["rit"].strip())
        if o["user"]:
            from django.contrib.auth import get_user_model
            u = get_user_model().objects.filter(email=o["user"].strip().lower()).first()
            if not u:
                self.stderr.write(self.style.ERROR(f"Usuario no encontrado: {o['user']}"))
                return
            qs = qs.filter(usuarios=u)
        causas = list(qs[: o["max"]] if o["max"] else qs)
        self.stdout.write(f"Causas a analizar (sin re-scrapear): {len(causas)}")
        if not causas:
            self.stdout.write("Nada que analizar (¿RIT correcto / causa procesada?).")
            return

        total = 0
        for c in causas:
            d = os.path.join(str(settings.PDF_STORAGE_ROOT), str(c.id))
            pdfs = sorted(glob.glob(os.path.join(d, "*.pdf")))
            if not pdfs:
                self.stdout.write(self.style.WARNING(f"  {c.rit}: sin PDF descargados (procésala primero)."))
                continue
            import sys

            def _prog(i, tot, path, _rit=c.rit):
                sys.stdout.write(f"\r  {_rit}: analizando PDF {i}/{tot}      ")
                sys.stdout.flush()

            try:
                n = _persist_fechas(c, [{"path": p, "meta": {}} for p in pdfs], d, progress=_prog)
                total += n
                sys.stdout.write("\r" + " " * 60 + "\r")  # limpia la línea de progreso
                self.stdout.write(f"  {c.rit} — {c.display_title}: {len(pdfs)} PDF → {n} fecha(s) de audiencia")
            except Exception as exc:  # noqa: BLE001
                self.stdout.write(self.style.WARNING(f"  {c.rit}: {exc}"))
        self.stdout.write(self.style.SUCCESS(
            f"Listo. {total} fecha(s) de audiencia detectada(s). Pruébalas en el chat de la causa."))
