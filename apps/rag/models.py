"""RAG consolidado en PostgreSQL + pgvector.

Reemplaza el SQLite-por-causa de la v1. Búsqueda híbrida en un solo store:
FTS en español (tsvector + GIN) + vectorial (pgvector + HNSW), filtrando por
organización y por el conjunto de causas en alcance (cross-causa).
"""
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from pgvector.django import HnswIndex, VectorField

EMBEDDING_DIM = 1024  # debe coincidir con settings.EMBEDDINGS_DIM (bge-m3)


class RagDocument(models.Model):
    class Status(models.TextChoices):
        INDEXED = "indexed", "Indexado"
        UNREADABLE = "unreadable", "No legible"
        STALE = "stale", "Obsoleto"

    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="rag_documents")
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, related_name="rag_documents")
    source_path = models.CharField(max_length=2000)
    content_hash = models.CharField(max_length=64, blank=True)
    size_bytes = models.BigIntegerField(default=0)
    pjud_meta = models.JSONField(default=dict, blank=True, help_text="cuaderno, folio, trámite, fecha…")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INDEXED)
    is_demand = models.BooleanField(default=False, help_text="Documento principal de la causa (la demanda)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "causa"])]
        verbose_name = "documento RAG"
        verbose_name_plural = "documentos RAG"

    def __str__(self) -> str:
        return self.source_path


class RagChunk(models.Model):
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="rag_chunks")
    causa = models.ForeignKey("causas.Causa", on_delete=models.CASCADE, related_name="rag_chunks")
    document = models.ForeignKey(RagDocument, on_delete=models.CASCADE, related_name="chunks")
    seq = models.IntegerField(default=0)
    content = models.TextField()
    content_tsv = SearchVectorField(null=True, blank=True)
    embedding = VectorField(dimensions=EMBEDDING_DIM, null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "causa"]),
            GinIndex(fields=["content_tsv"], name="rag_chunk_tsv_gin"),
            HnswIndex(
                name="rag_chunk_emb_hnsw",
                fields=["embedding"],
                m=16,
                ef_construction=64,
                opclasses=["vector_cosine_ops"],
            ),
        ]
        verbose_name = "chunk RAG"
        verbose_name_plural = "chunks RAG"

    def __str__(self) -> str:
        return f"chunk {self.seq} (doc {self.document_id})"
