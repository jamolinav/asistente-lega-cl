"""API HTTP del worker (long polling). Auth por bearer token (rotable, en Key Vault)."""
from __future__ import annotations

import json
import time

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import services


def _authorized(request) -> bool:
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    return bool(token) and token == settings.WORKER_API_TOKEN


@require_GET
def next_job(request):
    if not _authorized(request):
        return JsonResponse({"error": "unauthorized"}, status=401)
    from .models import WorkerHeartbeat
    WorkerHeartbeat.beat()  # el worker está vivo (para el bloqueo "on-premise caído")
    services.reclaim_stale()  # devuelve a 'pending' jobs colgados (worker caído a mitad)
    hold = int(request.GET.get("wait", settings.LONGPOLL_HOLD_SECONDS))
    hold = max(0, min(hold, settings.LONGPOLL_HOLD_MAX))
    deadline = time.time() + hold
    while True:
        job = services.claim_next(settings.JOB_VISIBILITY_SECONDS)
        if job is not None:
            return JsonResponse({"job": services.serialize_job(job)})
        if time.time() >= deadline:
            return JsonResponse({"job": None})
        time.sleep(1.0)


@csrf_exempt
@require_POST
def job_progress(request, job_id: int):
    if not _authorized(request):
        return JsonResponse({"error": "unauthorized"}, status=401)
    body = json.loads(request.body or "{}")
    services.update_progress(job_id, phase=body.get("phase"), percent=body.get("percent"),
                             message=body.get("message"))
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def job_result(request, job_id: int):
    if not _authorized(request):
        return JsonResponse({"error": "unauthorized"}, status=401)
    body = json.loads(request.body or "{}")
    if "error" in body and body["error"]:
        new_status = services.fail(job_id, str(body["error"]))
        return JsonResponse({"ok": True, "status": new_status})
    services.complete(job_id, body.get("result"))
    return JsonResponse({"ok": True, "status": "done"})
