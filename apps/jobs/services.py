"""Servicios de la cola: encolar, reclamo atómico, progreso, completar, reintentar, reclamar colgados.

El reclamo NO usa SELECT FOR UPDATE (propio de Postgres) sino un UPDATE atómico
condicionado por estado, que es seguro también sobre SQLite (BD-Azure en v1).
"""
from __future__ import annotations

from datetime import timedelta

from django.db.models import F
from django.utils import timezone

from .models import Job


def serialize_job(job: Job) -> dict:
    return {
        "id": job.id, "type": job.type, "payload": job.payload,
        "status": job.status, "attempts": job.attempts,
        "organization_id": job.organization_id,
    }


def enqueue(type: str, payload: dict | None = None, *, organization=None, priority: int = 0,
            idempotency_key: str = "", max_attempts: int = 3) -> Job:
    if idempotency_key:
        existing = (
            Job.objects.filter(idempotency_key=idempotency_key)
            .exclude(status=Job.Status.ERROR)
            .order_by("-id")
            .first()
        )
        if existing:
            return existing
    return Job.objects.create(
        type=type, payload=payload or {}, organization=organization, priority=priority,
        idempotency_key=idempotency_key, max_attempts=max_attempts,
    )


def claim_next(visibility_seconds: int = 600) -> Job | None:
    """Reclama atómicamente el siguiente Job pendiente (pending → running)."""
    now = timezone.now()
    deadline = now + timedelta(seconds=visibility_seconds)
    for _ in range(25):  # reintenta si otro worker ganó la carrera
        candidate_id = (
            Job.objects.filter(status=Job.Status.PENDING)
            .order_by("priority", "created_at", "id")
            .values_list("id", flat=True)
            .first()
        )
        if candidate_id is None:
            return None
        updated = Job.objects.filter(id=candidate_id, status=Job.Status.PENDING).update(
            status=Job.Status.RUNNING, claimed_at=now,
            visibility_deadline=deadline, attempts=F("attempts") + 1,
        )
        if updated:
            return Job.objects.get(id=candidate_id)
    return None


def update_progress(job_id: int, *, phase: str | None = None, percent: int | None = None,
                    message: str | None = None) -> None:
    fields = {}
    if phase is not None:
        fields["phase"] = phase
    if percent is not None:
        fields["percent"] = max(0, min(100, percent))
    if message is not None:
        fields["message"] = message[:255]
    if fields:
        Job.objects.filter(id=job_id).update(**fields)


def complete(job_id: int, result=None) -> None:
    Job.objects.filter(id=job_id).update(
        status=Job.Status.DONE, result=result, percent=100, phase="done", visibility_deadline=None,
    )


def fail(job_id: int, error: str, *, retry: bool = True) -> str:
    job = Job.objects.get(id=job_id)
    if retry and job.attempts < job.max_attempts:
        Job.objects.filter(id=job_id).update(
            status=Job.Status.PENDING, error=error, claimed_at=None, visibility_deadline=None,
        )
        return Job.Status.PENDING
    Job.objects.filter(id=job_id).update(status=Job.Status.ERROR, error=error, visibility_deadline=None)
    return Job.Status.ERROR


def reclaim_stale(now=None) -> int:
    """Devuelve a 'pending' los Jobs colgados en 'running' (visibility timeout)."""
    now = now or timezone.now()
    return Job.objects.filter(
        status=Job.Status.RUNNING, visibility_deadline__lt=now,
    ).update(status=Job.Status.PENDING, claimed_at=None, visibility_deadline=None)
