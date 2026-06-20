"""Interfaz de embeddings (proveedor-agnóstica). Implementación local en M3."""
from __future__ import annotations

from typing import Protocol


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalEmbeddingProvider:
    """Embeddings locales (bge-m3) en el worker on-premise. Carga perezosa en M3."""

    name = "local"

    def __init__(self, model_name: str = "BAAI/bge-m3", dim: int = 1024):
        self.model_name = model_name
        self.dim = dim
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # import perezoso (M3)
            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        return [v.tolist() for v in model.encode(texts, normalize_embeddings=True)]
