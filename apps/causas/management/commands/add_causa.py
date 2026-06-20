"""Ingresa una causa y dispara el scraping de PJUD.

Los nombres de corte/tribunal/tipo deben ser EXACTAMENTE el texto del combobox de PJUD.
Ej: python manage.py add_causa --email tu@correo.cl \\
      --corte "C.A. de Santiago" --tribunal "1º Juzgado Civil de Santiago" \\
      --tipo "C" --rol 13703 --anio 2025 --headful
"""
import os

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Crea una causa y la scrapea desde PJUD (Playwright)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--corte", required=True, help="Texto exacto del combobox Corte en PJUD")
        parser.add_argument("--tribunal", required=True, help="Texto exacto del combobox Tribunal en PJUD")
        parser.add_argument("--tipo", default="C", help="Tipo/Libro (texto del combobox), ej: C")
        parser.add_argument("--rol", type=int, required=True)
        parser.add_argument("--anio", type=int, required=True)
        parser.add_argument("--headful", action="store_true", help="Mostrar el navegador")
        parser.add_argument("--max-pdfs", type=int, default=0, help="0 = todos")
        parser.add_argument("--ingest", action="store_true", help="También indexar al RAG (descarga bge-m3)")

    def handle(self, *args, **o):
        from django.contrib.auth import get_user_model
        from apps.accounts.services import get_or_create_primary_org
        from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal
        from apps.causas.models import Causa
        from apps.scraping.service import scrape_and_ingest

        user = get_user_model().objects.get(email__iexact=o["email"])
        org = get_or_create_primary_org(user)
        comp, _ = Competencia.objects.get_or_create(codigo="civil", defaults={"nombre": "Civil"})
        corte, _ = Corte.objects.get_or_create(competencia=comp, pjud_value=o["corte"], defaults={"nombre": o["corte"]})
        trib, _ = Tribunal.objects.get_or_create(competencia=comp, corte=corte, pjud_value=o["tribunal"], defaults={"nombre": o["tribunal"]})
        libro, _ = LibroTipo.objects.get_or_create(competencia=comp, pjud_value=o["tipo"], defaults={"nombre": o["tipo"]})
        causa, _ = Causa.objects.get_or_create(
            organization=org, competencia=comp, corte=corte, tribunal=trib, libro_tipo=libro,
            rol=o["rol"], anio=o["anio"], defaults={"status": "new"})
        causa.usuarios.add(user)

        download_dir = os.path.join(str(getattr(settings, "PDF_STORAGE_ROOT", "/tmp")), str(causa.id))
        embedder = None
        if o["ingest"]:
            from apps.llm.embeddings import LocalEmbeddingProvider
            embedder = LocalEmbeddingProvider()

        self.stdout.write(f"Scrapeando causa {causa.rit} (id={causa.id})… (headful={o['headful']})")
        result = scrape_and_ingest(
            causa, download_dir=download_dir, embedder=embedder,
            headless=not o["headful"], max_pdfs=o["max_pdfs"], ingest=o["ingest"],
            progress=lambda **k: self.stdout.write(f"  {k.get('message','')}"))

        if not result.found:
            self.stdout.write(self.style.WARNING("Causa NO encontrada en PJUD (revisa corte/tribunal/tipo/rol/año)."))
            return
        self.stdout.write(self.style.SUCCESS(
            f"OK → status={causa.status} | litigantes={len(result.litigantes)} | "
            f"trámites={len(result.historia)} | PDFs={len(result.pdf_files)} | dir={download_dir}"))
        if result.error:
            self.stdout.write(self.style.WARNING(f"Con advertencias: {result.error}"))
        if not o["ingest"]:
            self.stdout.write(f"Para indexar al RAG: python manage.py ingest_causa_pdfs --causa-id {causa.id} --dir {download_dir}")
