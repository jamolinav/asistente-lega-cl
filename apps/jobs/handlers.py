"""Registry de handlers del worker on-premise. Cada tipo de Job → una función."""
from __future__ import annotations

TASK_REGISTRY: dict[str, callable] = {}


def register_handler(name: str):
    def deco(fn):
        TASK_REGISTRY[name] = fn
        return fn
    return deco


@register_handler("chat_answer")
def handle_chat_answer(payload: dict) -> dict:
    from apps.chat.models import Conversation
    from apps.chat.services import answer_question
    from apps.jobs.services import update_progress
    from apps.llm.embeddings import LocalEmbeddingProvider

    job_id = payload.get("_job_id")
    progress = None
    if job_id is not None:
        def progress(*, phase=None, percent=None, message=None):
            update_progress(job_id, phase=phase, percent=percent, message=message)

    conversation = Conversation.objects.get(id=payload["conversation_id"])
    resp = answer_question(
        conversation=conversation, user_input=payload["user_input"],
        embedder=LocalEmbeddingProvider(), tier=payload.get("tier", "standard"),
        user_already_persisted=payload.get("user_already_persisted", False),
        progress=progress,
    )
    # Sugerencias contextuales (chips de seguimiento). Best-effort: no rompen la respuesta.
    suggestions = []
    try:
        if progress:
            progress(phase="working", percent=92, message="Preparando sugerencias…")
        from apps.chat.services import suggest_followups
        suggestions = suggest_followups(
            conversation=conversation, user_input=payload["user_input"], answer=resp.content)
    except Exception:  # noqa: BLE001
        suggestions = []
    return {"content": resp.content, "tokens": resp.usage.total, "suggestions": suggestions}


@register_handler("scrape_causa")
def handle_scrape_causa(payload: dict) -> dict:
    import os

    from django.conf import settings

    from apps.causas.models import Causa
    from apps.llm.embeddings import LocalEmbeddingProvider
    from apps.scraping.service import scrape_and_ingest

    causa = Causa.objects.get(id=payload["causa_id"])
    download_dir = os.path.join(getattr(settings, "PDF_STORAGE_ROOT", "/tmp"), str(causa.id))
    os.makedirs(download_dir, exist_ok=True)

    # Progreso en vivo para el front (mensajes no técnicos). Tolerante: scrape_and_ingest llama
    # progress(phase=, percent=, message=) y la detección de fechas progress(i, total, path).
    job_id = payload.get("_job_id")

    def _progress(*args, phase=None, percent=None, message=None, **_):
        if job_id is None:
            return
        if message is None and len(args) >= 2:
            message = f"Revisando documentos ({args[0]}/{args[1]})…"
        from apps.jobs.services import update_progress
        update_progress(job_id, phase=phase, percent=percent, message=message)

    try:
        result = scrape_and_ingest(causa, download_dir=download_dir, embedder=LocalEmbeddingProvider(),
                                   force_refresh=bool(payload.get("force")), progress=_progress)
    except Exception:
        # Si el scrape revienta (p.ej. falta Playwright en el worker), no dejar la causa
        # colgada en 'processing': márcala 'error' para que se pueda reintentar desde la web.
        Causa.objects.filter(id=causa.id, status=Causa.Status.PROCESSING).update(status=Causa.Status.ERROR)
        raise
    # Cobro del procesamiento manual ("Procesar PJUD") — solo si se encontró la causa.
    if result.found and payload.get("bill_service") and payload.get("user_id"):
        try:
            from django.contrib.auth import get_user_model

            from apps.causas.billing import bill_manual_update
            u = get_user_model().objects.filter(id=payload["user_id"]).first()
            if u:
                bill_manual_update(u, causa, service=payload["bill_service"])
        except Exception:  # noqa: BLE001
            pass
    # Avisos urgentes al instante tras detectar trámites nuevos.
    try:
        from apps.notifications.service import flush_urgent_notifications
        flush_urgent_notifications()
    except Exception:  # noqa: BLE001
        pass
    return {"found": result.found, "status": causa.status, "pdfs": len(result.pdf_files),
            "nuevos": getattr(result, "nuevos", 0)}


def process_job(job: dict) -> dict:
    handler = TASK_REGISTRY.get(job["type"])
    if handler is None:
        raise ValueError(f"Sin handler para el tipo de job: {job['type']}")
    payload = job.get("payload") or {}
    if job.get("id") is not None:
        payload = {**payload, "_job_id": job["id"]}  # para reportar progreso al usuario
    return handler(payload)
