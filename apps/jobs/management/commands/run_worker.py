"""Worker on-premise: loop de long polling contra la API de la nube.

Uso (on-premise): python manage.py run_worker --api https://miapp.azurewebsites.net
"""
from __future__ import annotations

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

logger = logging.getLogger("jobs")


class Command(BaseCommand):
    help = "Procesa Jobs desde la nube por long polling (worker on-premise)."

    def add_arguments(self, parser):
        parser.add_argument("--api", required=True, help="URL base de la app en la nube")
        parser.add_argument("--wait", type=int, default=settings.LONGPOLL_HOLD_SECONDS)

    def handle(self, *args, **opts):
        import httpx

        from apps.jobs import outbox
        from apps.jobs.handlers import process_job

        api = opts["api"].rstrip("/")
        headers = {"Authorization": f"Bearer {settings.WORKER_API_TOKEN}"}
        self.stdout.write(self.style.SUCCESS(f"Worker iniciado → {api}"))

        with httpx.Client(timeout=opts["wait"] + 20, headers=headers) as client:
            while True:
                try:
                    # 1) reintentar resultados pendientes en la outbox
                    for item in outbox.drain():
                        try:
                            client.post(f"{api}/api/jobs/{item['job_id']}/result", json=item["payload"])
                        except Exception:
                            outbox.save(item["job_id"], item["payload"])

                    # 2) pedir el siguiente job (long poll)
                    r = client.get(f"{api}/api/jobs/next", params={"wait": opts["wait"]})
                    job = r.json().get("job")
                    if not job:
                        continue

                    # 3) procesar
                    try:
                        result_payload = {"result": process_job(job)}
                    except Exception as exc:  # noqa: BLE001
                        result_payload = {"error": str(exc)}

                    # 4) subir resultado (o a la outbox si falla)
                    try:
                        client.post(f"{api}/api/jobs/{job['id']}/result", json=result_payload)
                    except Exception:
                        outbox.save(job["id"], result_payload)

                except httpx.TimeoutException:
                    continue
                except Exception as exc:  # noqa: BLE001
                    logger.error("Worker error: %s", exc)
                    time.sleep(5)
