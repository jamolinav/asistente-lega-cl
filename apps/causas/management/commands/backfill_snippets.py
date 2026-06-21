"""Rellena en la BD los PNG de recortes ya existentes (FechaSnippetImage), leyéndolos del disco.

Correr ON-PREMISE (donde viven los archivos `snippet_path`). Tras correrlo, el App Service puede
mostrar las imágenes en el chat. Uso: python manage.py backfill_snippets [--force]
"""
import os

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Guarda en la BD los PNG de recortes existentes (para servirlos desde la nube)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Re-guarda aunque ya exista en la BD.")

    def handle(self, *args, **o):
        from apps.causas.models import FechaRelevante, FechaSnippetImage

        qs = FechaRelevante.objects.exclude(snippet_path="")
        if not o["force"]:
            qs = qs.filter(snippet_image__isnull=True)
        n_ok = n_miss = 0
        for fr in qs.iterator():
            path = fr.snippet_path
            if not path or not os.path.exists(path):
                n_miss += 1
                continue
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f"  fecha {fr.id}: {exc}")
                n_miss += 1
                continue
            if not data:
                n_miss += 1
                continue
            FechaSnippetImage.objects.update_or_create(fecha=fr, defaults={"png": data})
            n_ok += 1
        self.stdout.write(self.style.SUCCESS(f"Recortes guardados en BD: {n_ok} · sin archivo: {n_miss}"))
