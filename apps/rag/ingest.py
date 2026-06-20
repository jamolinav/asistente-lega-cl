"""Ingesta incremental: extrae texto, chunkea, embebe (local) y persiste en pgvector."""
from __future__ import annotations

import hashlib
import re

from django.contrib.postgres.search import SearchVector
from django.db import transaction

from .chunking import chunk_legal_text
from .extract import extract_pdf_text
from .models import RagChunk, RagDocument

# Postgres rechaza NUL (0x00) en campos TEXT; algunos PDF traen bytes de control en su texto.
_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_text(text: str) -> str:
    """Quita NUL y otros caracteres de control (conserva \\t \\n \\r)."""
    return _CTRL_CHARS.sub("", text) if text else text


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@transaction.atomic
def ingest_pdf(*, causa, source_path: str, embedder, pjud_meta: dict | None = None, is_demand: bool = False) -> RagDocument:
    """Procesa un PDF hacia el RAG de una causa. Incremental por content_hash.

    `embedder` implementa EmbeddingProvider (apps.llm.embeddings.LocalEmbeddingProvider).
    """
    pjud_meta = pjud_meta or {}
    text = _clean_text(extract_pdf_text(source_path))
    content_hash = _hash(text)

    doc = RagDocument.objects.filter(causa=causa, source_path=source_path).first()
    if doc and doc.content_hash == content_hash and doc.status == RagDocument.Status.INDEXED:
        return doc  # sin cambios

    if doc:
        doc.chunks.all().delete()
    else:
        doc = RagDocument(causa=causa, organization=causa.organization, source_path=source_path)

    doc.content_hash = content_hash
    doc.pjud_meta = pjud_meta
    doc.is_demand = is_demand

    if not text:
        doc.status = RagDocument.Status.UNREADABLE
        doc.save()
        return doc

    chunks = chunk_legal_text(text)
    vectors = embedder.embed(chunks) if chunks else []
    doc.status = RagDocument.Status.INDEXED
    doc.save()

    RagChunk.objects.bulk_create(
        [
            RagChunk(
                organization=causa.organization, causa=causa, document=doc,
                seq=i, content=c, embedding=vectors[i], meta=pjud_meta,
            )
            for i, c in enumerate(chunks)
        ],
        batch_size=200,
    )
    # Poblar el tsvector (FTS español) de los chunks recién creados.
    RagChunk.objects.filter(document=doc).update(
        content_tsv=SearchVector("content", config="spanish")
    )
    return doc
