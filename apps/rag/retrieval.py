"""Búsqueda híbrida: pgvector (coseno + HNSW) + tsvector (FTS español), fusión RRF.

Un solo store consolidado, filtrando por el conjunto de causas EN ALCANCE (las que
el usuario sigue: una, varias o todas → cross-causa). La causa es global y compartida;
el control de acceso (qué causas sigue cada usuario) lo aplica quien arma `causa_ids`.
"""
from __future__ import annotations

from typing import Sequence

from django.contrib.postgres.search import SearchQuery, SearchRank
from pgvector.django import CosineDistance

from .models import RagChunk


def rrf_fuse(rankings: Sequence[Sequence[int]], *, k: int = 60) -> list[int]:
    """Reciprocal Rank Fusion de varias listas de ids ordenadas (mejor primero)."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, _id in enumerate(ranking):
            scores[_id] = scores.get(_id, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=lambda i: scores[i], reverse=True)


def _scope(causa_ids: Sequence[int]):
    # Siempre acotado a causas explícitas (nunca todo el store global).
    return RagChunk.objects.filter(causa_id__in=list(causa_ids))


def vector_candidates(causa_ids, query_embedding, limit: int = 40) -> list[int]:
    qs = _scope(causa_ids).exclude(embedding=None)
    return list(
        qs.annotate(dist=CosineDistance("embedding", query_embedding))
        .order_by("dist")
        .values_list("id", flat=True)[:limit]
    )


def lexical_candidates(causa_ids, query: str, limit: int = 40) -> list[int]:
    sq = SearchQuery(query, config="spanish")
    qs = _scope(causa_ids).filter(content_tsv=sq)
    return list(
        qs.annotate(rank=SearchRank("content_tsv", sq))
        .order_by("-rank")
        .values_list("id", flat=True)[:limit]
    )


def demand_chunk_ids(causa_id, limit: int = 2) -> list[int]:
    """IDs de chunks de la DEMANDA (documento principal) de una causa."""
    return list(
        RagChunk.objects.filter(causa_id=causa_id, document__is_demand=True)
        .order_by("seq").values_list("id", flat=True)[:limit]
    )


def hybrid_search(*, causa_ids, query: str, query_embedding,
                  k: int = 8, candidate_k: int = 40, include_demand: bool = True) -> list[RagChunk]:
    causa_list = [c for c in (causa_ids or []) if c is not None]
    if not causa_list:
        return []  # sin causas en alcance → nada que buscar (seguridad)
    vec = vector_candidates(causa_list, query_embedding, candidate_k)
    lex = lexical_candidates(causa_list, query, candidate_k)
    fused = rrf_fuse([vec, lex])
    if include_demand and len(causa_list) == 1:
        fused = list(dict.fromkeys(demand_chunk_ids(causa_list[0]) + fused))
    fused = fused[:k]
    by_id = {c.id: c for c in RagChunk.objects.filter(id__in=fused).select_related("document")}
    return [by_id[i] for i in fused if i in by_id]
