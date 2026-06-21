"""Vistas del chat. Modo INLINE (single-node/dev), pero con UX asíncrona vía fetch."""
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from .models import ChatMessage, Conversation
from .services import answer_question

_EMBEDDER = None


def _embedder():
    """Embedder local cacheado en memoria (no recarga el modelo en cada request)."""
    global _EMBEDDER
    if _EMBEDDER is None:
        from apps.llm.embeddings import LocalEmbeddingProvider
        _EMBEDDER = LocalEmbeddingProvider()
    return _EMBEDDER


def _user_org(user):
    from apps.accounts.services import get_or_create_primary_org
    return get_or_create_primary_org(user)


@login_required
def conversation_list(request):
    convos = list(Conversation.objects.filter(user=request.user)
                  .select_related("causa").prefetch_related("messages"))
    for convo in convos:
        # título visible = carátula (cómo el abogado reconoce la causa)
        if convo.causa:
            convo.display_title = convo.causa.caratulado or convo.causa.rit
        else:
            convo.display_title = convo.title or "Conversación general"
        # descripción = cómo inició la conversación (primer mensaje del usuario)
        first_user = next((m for m in convo.messages.all() if m.role == "user"), None)
        txt = (first_user.content or "").strip() if first_user else ""
        convo.preview = (txt[:90] + "…") if len(txt) > 90 else (txt or "Sin mensajes aún")
    from apps.causas.models import Causa
    causas = Causa.objects.filter(usuarios=request.user).order_by("-id")
    return render(request, "chat/list.html", {"conversations": convos, "causas": causas})


@login_required
def new_conversation(request):
    org = _user_org(request.user)
    causa = None
    causa_id = request.POST.get("causa_id") or request.GET.get("causa_id")
    if causa_id:
        from apps.causas.models import Causa
        causa = Causa.objects.filter(usuarios=request.user, pk=causa_id).first()
    convo = Conversation.objects.create(
        organization=org, user=request.user, causa=causa,
        title=(causa.caratulado or f"Consulta {causa.rit}") if causa else "Nueva conversación")
    return redirect("chat_detail", pk=convo.pk)


@login_required
def conversation_detail(request, pk):
    from django.db.models import Q
    from django.utils import timezone

    from .models import SuggestedQuestion

    convo = get_object_or_404(Conversation, pk=pk, user=request.user)
    msgs = [{"role": m.role, "content": m.content,
             "ts": timezone.localtime(m.created_at).isoformat()} for m in convo.messages.all()]
    scope = "causa" if convo.causa_id else "general"
    suggested = list(SuggestedQuestion.objects.filter(is_active=True)
                     .filter(Q(scope=scope) | Q(scope="ambas"))
                     .values_list("text", flat=True)[:8])
    return render(request, "chat/conversation.html",
                  {"conversation": convo, "messages_json": msgs, "suggested": suggested})


@login_required
def post_message(request, pk):
    convo = get_object_or_404(Conversation, pk=pk, user=request.user)
    text = (request.POST.get("message") or "").strip()
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    if not text:
        return JsonResponse({"error": "Mensaje vacío"}, status=400) if is_ajax else redirect("chat_detail", pk=convo.pk)

    # Modo asíncrono (2 sitios): el web encola y el worker on-premise procesa.
    if getattr(settings, "CHAT_ASYNC", False):
        return _post_async(convo, text)

    # Modo inline (single-node / dev): responde en la misma request.
    try:
        resp = answer_question(conversation=convo, user_input=text, embedder=_embedder())
        content = resp.content or "(sin respuesta)"
    except Exception as exc:  # noqa: BLE001
        content = f"Ocurrió un error procesando tu consulta: {exc}"
        ChatMessage.objects.create(conversation=convo, role="assistant", content=content, provider="system")
    if is_ajax:
        return JsonResponse({"role": "assistant", "content": content})
    return redirect("chat_detail", pk=convo.pk)


def _post_async(convo, text):
    """Encola la pregunta como Job (procesado por el worker on-premise).

    Aplica: bloqueo si on-premise está caído (heartbeat) y "una pregunta en vuelo"
    por conversación. El mensaje del usuario se persiste aquí (sobrevive F5/re-login).
    """
    from apps.jobs.models import Job, WorkerHeartbeat
    from apps.jobs.services import enqueue, update_progress

    if not WorkerHeartbeat.is_alive(getattr(settings, "WORKER_HEARTBEAT_MAX_AGE", 120)):
        return JsonResponse({"error": "El servicio de análisis no está disponible en este momento "
                                      "(on-premise sin conexión). Intenta nuevamente en unos minutos.",
                             "down": True}, status=503)

    if Job.objects.filter(type="chat_answer", payload__conversation_id=convo.id,
                          status__in=[Job.Status.PENDING, Job.Status.RUNNING]).exists():
        return JsonResponse({"error": "Ya hay una pregunta en proceso en esta conversación. "
                                      "Espera la respuesta antes de enviar otra.", "busy": True}, status=409)

    ChatMessage.objects.create(conversation=convo, role="user", content=text)
    job = enqueue("chat_answer",
                  {"conversation_id": convo.id, "user_input": text, "tier": "standard",
                   "user_already_persisted": True},
                  organization=convo.organization)
    update_progress(job.id, phase="queued", percent=5, message="En cola…")
    return JsonResponse({"job_id": job.id, "status": job.status})


@login_required
def chat_state(request, pk):
    """Estado de la pregunta en vuelo de una conversación (para polling / reanudación)."""
    convo = get_object_or_404(Conversation, pk=pk, user=request.user)
    from apps.jobs.models import Job
    job = (Job.objects.filter(type="chat_answer", payload__conversation_id=convo.id)
           .order_by("-id").first())
    if job is None:
        return JsonResponse({"status": "idle"})
    data = {"job_id": job.id, "status": job.status, "phase": job.phase,
            "percent": job.percent, "message": job.message}
    if job.status == Job.Status.DONE:
        result = job.result or {}
        data["content"] = result.get("content") or "(sin respuesta)"
        data["suggestions"] = result.get("suggestions") or []
    elif job.status == Job.Status.ERROR:
        data["content"] = "Ocurrió un error procesando tu consulta. Intenta de nuevo."
    return JsonResponse(data)
