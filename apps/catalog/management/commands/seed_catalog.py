"""Carga el catálogo (competencias, cortes, tribunales, libros) desde un dumpdata de la v1.

El scraper selecciona los combobox de PJUD por TEXTO visible, por eso pjud_value = nombre.
Idempotente. Uso:
  python manage.py seed_catalog --file apps/catalog/data/catalog_v1.json
"""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify

from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal


def _last(model_label):
    return model_label.split(".")[-1].lower()


def _app(model_label):
    return model_label.split(".")[0].lower()


class Command(BaseCommand):
    help = "Carga el catálogo desde un dumpdata de la v1 (civil.Competencia/Corte/Tribunal/LibroTipo)."

    def add_arguments(self, parser):
        parser.add_argument("--file", default="apps/catalog/data/catalog_v1.json")
        parser.add_argument("--competencia-codigo", default=None,
                            help="Forzar el código de la competencia (ej: civil). Por defecto se deriva del nombre.")

    def handle(self, *args, **o):
        path = Path(o["file"])
        if not path.exists():
            path = Path(settings.BASE_DIR) / o["file"]
        if not path.exists():
            raise CommandError(f"No se encontró el archivo: {o['file']}")
        data = json.loads(path.read_text(encoding="utf-8"))

        comp_by_key, corte_by_key = {}, {}
        nc = ncorte = ntrib = nlibro = 0

        for it in data:
            if _last(it["model"]) == "competencia":
                nombre = it["fields"]["nombre"]
                codigo = o["competencia_codigo"] or slugify(nombre) or f"comp{it['pk']}"
                obj, created = Competencia.objects.get_or_create(codigo=codigo, defaults={"nombre": nombre})
                comp_by_key[(_app(it["model"]), it["pk"])] = obj
                nc += int(created)

        for it in data:
            if _last(it["model"]) == "corte":
                f = it["fields"]
                comp = comp_by_key.get((_app(it["model"]), f.get("competencia")))
                if comp is None:
                    continue
                obj, c = Corte.objects.get_or_create(competencia=comp, pjud_value=f["nombre"],
                                                     defaults={"nombre": f["nombre"]})
                corte_by_key[(_app(it["model"]), it["pk"])] = obj
                ncorte += int(c)

        for it in data:
            if _last(it["model"]) == "tribunal":
                f = it["fields"]
                corte = corte_by_key.get((_app(it["model"]), f.get("corte")))
                if corte is None:
                    continue
                _, c = Tribunal.objects.get_or_create(competencia=corte.competencia, corte=corte,
                                                      pjud_value=f["nombre"], defaults={"nombre": f["nombre"]})
                ntrib += int(c)

        for it in data:
            if _last(it["model"]) == "librotipo":
                f = it["fields"]
                comp = comp_by_key.get((_app(it["model"]), f.get("competencia")))
                if comp is None:
                    continue
                _, c = LibroTipo.objects.get_or_create(competencia=comp, pjud_value=f["nombre"],
                                                       defaults={"nombre": f["nombre"]})
                nlibro += int(c)

        self.stdout.write(self.style.SUCCESS(
            f"Catálogo cargado: +{nc} competencias, +{ncorte} cortes, +{ntrib} tribunales, +{nlibro} libros."))
