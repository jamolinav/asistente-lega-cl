"""Reprocesa al RAG los PDFs ya descargados de una causa (chunking + embeddings locales).

Uso: python manage.py ingest_causa_pdfs --causa-id 12 --dir /ruta/a/los/pdfs
Útil para reprocesar desde cero las causas existentes sin re-scrapear.
"""
import glob
import os

from django.core.management.base import BaseCommand

from apps.causas.models import Causa


class Command(BaseCommand):
    help = "Ingesta los PDFs de una causa al RAG (pgvector) con embeddings locales."

    def add_arguments(self, parser):
        parser.add_argument("--causa-id", type=int, required=True)
        parser.add_argument("--dir", required=True, help="Carpeta con los PDFs de la causa")

    def handle(self, *args, **opts):
        from apps.llm.embeddings import LocalEmbeddingProvider
        from apps.rag.ingest import ingest_pdf

        causa = Causa.objects.get(id=opts["causa_id"])
        pdfs = sorted(glob.glob(os.path.join(opts["dir"], "**", "*.pdf"), recursive=True))
        if not pdfs:
            self.stderr.write("No se encontraron PDFs en la carpeta.")
            return
        embedder = LocalEmbeddingProvider()
        self.stdout.write(f"Ingestando {len(pdfs)} PDFs de la causa {causa.rit}…")
        for i, path in enumerate(pdfs, 1):
            doc = ingest_pdf(causa=causa, source_path=path, embedder=embedder,
                             pjud_meta={"filename": os.path.basename(path)})
            self.stdout.write(f"  [{i}/{len(pdfs)}] {os.path.basename(path)} → {doc.status}")
        causa.status = Causa.Status.READY
        causa.save(update_fields=["status"])
        self.stdout.write(self.style.SUCCESS("Listo."))
