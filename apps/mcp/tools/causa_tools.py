"""Implementación de las tools de dominio (causas + RAG). Acceso por SEGUIMIENTO.

La causa es global/compartida; el alcance de cada usuario son las causas que sigue
(`ctx.accessible_causa_ids`, o `usuarios=ctx.user` si no viene precalculado).

No importan pgvector: el RAG se accede vía ctx.retriever (lo arma el orquestador con
el embedder local). Así esta capa es testeable sin Postgres.
"""
from __future__ import annotations

from .base import ToolContext, register


def _scoped_causas(ctx: ToolContext):
    """Queryset de causas que el usuario puede ver (las que sigue)."""
    from apps.causas.models import Causa
    if ctx.accessible_causa_ids is not None:
        return Causa.objects.filter(pk__in=ctx.accessible_causa_ids)
    if ctx.user is not None:
        return Causa.objects.filter(usuarios=ctx.user)
    return Causa.objects.none()


def _accessible_ids(ctx: ToolContext) -> set:
    if ctx.accessible_causa_ids is not None:
        return set(ctx.accessible_causa_ids)
    return set(_scoped_causas(ctx).values_list("id", flat=True))


@register(
    "get_causa",
    "Obtiene los datos de una causa (carátula, tribunal, estado, etapa). Requiere causa_id o RIT.",
    {"type": "object", "properties": {
        "causa_id": {"type": "integer", "description": "ID interno de la causa"},
        "rit": {"type": "string", "description": "RIT, ej: C-13703-2025"},
    }},
)
def get_causa(args, ctx):
    causa = None
    if args.get("causa_id"):
        causa = _scoped_causas(ctx).filter(pk=args["causa_id"]).first()
    elif args.get("rit"):
        causa = _scoped_causas(ctx).filter(rit=args["rit"]).first()
    if causa is None:
        return {"found": False, "error": "Causa no encontrada"}
    return {
        "found": True, "causa_id": causa.pk, "rit": causa.rit,
        "caratulado": causa.caratulado, "tribunal": causa.tribunal.nombre,
        "status": causa.status, "etapa": causa.etapa, "estado_proc": causa.estado_proc,
    }


@register(
    "get_litigantes",
    "Lista las partes (litigantes) de una causa: participante, RUT, nombre.",
    {"type": "object", "properties": {
        "causa_id": {"type": "integer", "description": "ID de la causa"},
    }, "required": ["causa_id"]},
)
def get_litigantes(args, ctx):
    from apps.causas.models import Litigante
    causa_id = args.get("causa_id") or ctx.default_causa_id
    if causa_id not in _accessible_ids(ctx):
        return {"causa_id": causa_id, "litigantes": [], "count": 0, "error": "Causa fuera de alcance"}
    items = list(
        Litigante.objects.filter(causa_id=causa_id)
        .values("participante", "rut", "persona", "nombre_razon_social")
    )
    return {"causa_id": causa_id, "litigantes": items, "count": len(items)}


@register(
    "get_historia",
    "Trámites recientes del historial de una causa (folio, trámite, fecha, etapa).",
    {"type": "object", "properties": {
        "causa_id": {"type": "integer"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10},
    }, "required": ["causa_id"]},
)
def get_historia(args, ctx):
    from apps.causas.models import Historia
    causa_id = args.get("causa_id") or ctx.default_causa_id
    if causa_id not in _accessible_ids(ctx):
        return {"causa_id": causa_id, "tramites": [], "count": 0, "error": "Causa fuera de alcance"}
    limit = min(int(args.get("limit", 10)), 20)
    items = list(
        Historia.objects.filter(cuaderno__causa_id=causa_id)
        .order_by("-id").values("folio", "tramite", "desc_tramite", "fec_tramite", "etapa")[:limit]
    )
    return {"causa_id": causa_id, "tramites": items, "count": len(items)}


@register(
    "rag_query",
    "Búsqueda semántica (RAG) sobre los documentos de UNA causa. Devuelve fragmentos con su fuente.",
    {"type": "object", "properties": {
        "causa_id": {"type": "integer"},
        "question": {"type": "string"},
        "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
    }, "required": ["question"]},
)
def rag_query(args, ctx):
    if ctx.retriever is None:
        return {"error": "retriever no disponible en este contexto"}
    causa_id = args.get("causa_id") or ctx.default_causa_id
    question = args["question"]
    k = int(args.get("k", 8))
    chunks = ctx.retriever(causa_ids=[causa_id] if causa_id else None, query=question, k=k)
    return {
        "causa_id": causa_id, "question": question,
        "results": [{"content": c["content"], "source": c.get("meta", {})} for c in chunks],
    }


@register(
    "rag_query_cross",
    "Búsqueda RAG sobre VARIAS causas del usuario (coincidencias / patrones). Omite causa_ids para todas.",
    {"type": "object", "properties": {
        "question": {"type": "string"},
        "causa_ids": {"type": "array", "items": {"type": "integer"}},
        "k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
    }, "required": ["question"]},
)
def rag_query_cross(args, ctx):
    if ctx.retriever is None:
        return {"error": "retriever no disponible en este contexto"}
    question = args["question"]
    k = int(args.get("k", 8))
    chunks = ctx.retriever(causa_ids=args.get("causa_ids"), query=question, k=k)
    return {
        "question": question,
        "results": [{"content": c["content"], "source": c.get("meta", {}), "causa_id": c.get("causa_id")} for c in chunks],
    }


@register(
    "find_parte",
    "Busca en qué causas del usuario aparece un RUT (cross-causa).",
    {"type": "object", "properties": {
        "rut": {"type": "string", "description": "RUT a buscar"},
    }, "required": ["rut"]},
)
def find_parte(args, ctx):
    from apps.causas.models import Litigante
    rut = args["rut"]
    qs = Litigante.objects.filter(causa_id__in=_accessible_ids(ctx), rut=rut).select_related("causa")
    causas = sorted({(li.causa_id, li.causa.rit) for li in qs})
    return {"rut": rut, "causas": [{"causa_id": cid, "rit": rit} for cid, rit in causas], "count": len(causas)}


@register(
    "get_demanda",
    "Devuelve el texto de la DEMANDA (documento principal de la causa, con todo lo esencial).",
    {"type": "object", "properties": {"causa_id": {"type": "integer"}}, "required": ["causa_id"]},
)
def get_demanda(args, ctx):
    from apps.rag.models import RagChunk
    causa_id = args.get("causa_id") or ctx.default_causa_id
    if causa_id not in _accessible_ids(ctx):
        return {"found": False, "message": "Causa fuera de alcance."}
    contents = list(
        RagChunk.objects.filter(causa_id=causa_id, document__is_demand=True)
        .order_by("seq").values_list("content", flat=True)[:30]
    )
    if not contents:
        return {"found": False, "message": "La demanda aun no esta indexada para esta causa."}
    return {"found": True, "causa_id": causa_id, "demanda": "\n".join(contents)[:8000]}


@register(
    "get_audiencias",
    "Fechas de AUDIENCIA / comparendo / remate detectadas en los documentos de una causa "
    "(incluye fechas que venían en imágenes escaneadas o manuscritas, vía OCR). Cada una trae "
    "un `snippet_url`: una IMAGEN recortada del documento que muestra la fecha. Cuando informes "
    "una fecha al usuario, INCLÚYELA en tu respuesta como imagen markdown: ![fecha](snippet_url).",
    {"type": "object", "properties": {
        "causa_id": {"type": "integer"},
        "tipo": {"type": "string", "description": "filtro opcional, ej 'audiencia'"},
    }, "required": ["causa_id"]},
)
def get_audiencias(args, ctx):
    from apps.causas.models import FechaRelevante
    causa_id = args.get("causa_id") or ctx.default_causa_id
    if causa_id not in _accessible_ids(ctx):
        return {"error": "Causa fuera de alcance", "audiencias": [], "count": 0}
    qs = FechaRelevante.objects.filter(causa_id=causa_id).order_by("fecha", "id")
    if args.get("tipo"):
        qs = qs.filter(tipo__icontains=args["tipo"])
    items = [{
        "tipo": fr.tipo,
        "fecha": fr.fecha.isoformat() if fr.fecha else fr.fecha_texto,
        "fecha_texto": fr.fecha_texto,
        "contexto": fr.contexto,
        "via_ocr": fr.via_ocr,
        "snippet_url": (f"/causas/fecha/{fr.id}/imagen/" if fr.snippet_path else ""),
    } for fr in qs[:50]]
    return {"causa_id": causa_id, "audiencias": items, "count": len(items)}
