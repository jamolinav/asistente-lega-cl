"""Carga inicial (baseline) masiva de causas: las procesa por primera vez SIN notificar.

Para causas que ya se venían siguiendo en otro sistema: trae todo desde PJUD y establece
la línea base, sin avisar de trámites históricos. Desde la próxima actualización (cadencia)
sí se detectan y notifican SOLO los trámites nuevos.

Uso:
  python manage.py baseline_causas                          # todas las 'nuevas', 1 a la vez
  python manage.py baseline_causas --user abogado@x.cl      # solo las de un usuario
  python manage.py baseline_causas --max 80                 # hasta 80 por corrida (secuencial)
  python manage.py baseline_causas --concurrency 3          # 3 causas EN PARALELO
  python manage.py baseline_causas --concurrency 3 --delay 5  # 3 en paralelo, arranque escalonado
  python manage.py baseline_causas --status all --force     # reprocesa todas
  python manage.py baseline_causas --no-ingest              # solo metadatos (sin indexar PDFs)
"""
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Carga inicial (baseline) de causas SIN notificar (primera vez)."

    def add_arguments(self, parser):
        parser.add_argument("--user", default="", help="Email: solo causas seguidas por ese usuario.")
        parser.add_argument("--rit", default="", help="RIT exacto, ej C-6129-2022 (una causa puntual).")
        parser.add_argument("--status", default="new", help="new (default) | all | error | no_info | <status>.")
        parser.add_argument("--max", type=int, default=0, help="Máximo de causas POR CORRIDA (0 = sin límite).")
        parser.add_argument("--concurrency", type=int, default=1,
                            help="Cuántas causas procesar EN PARALELO (default 1 = una a la vez). 2-4 recomendado.")
        parser.add_argument("--delay", type=int, default=0,
                            help="Pausa en seg entre arranques (escalona PJUD; útil con o sin concurrencia).")
        parser.add_argument("--force", action="store_true",
                            help="Reprocesa aunque ya esté 'ready' Y re-descarga los PDF (reproceso limpio).")
        parser.add_argument("--no-ingest", action="store_true", help="No indexa PDFs (solo metadatos).")
        parser.add_argument("--headful", action="store_true", help="Fuerza navegador VISIBLE (PJUD lo requiere).")
        parser.add_argument("--headless", action="store_true", help="Fuerza navegador oculto (PJUD suele bloquearlo).")
        parser.add_argument("--bill", action="store_true", help="Cobra el alta (causa_onboarding) a los seguidores.")

    def handle(self, *args, **o):
        from apps.causas.models import Causa

        qs = Causa.objects.all().order_by("id")
        if o["user"]:
            from django.contrib.auth import get_user_model
            u = get_user_model().objects.filter(email=o["user"].strip().lower()).first()
            if not u:
                self.stderr.write(self.style.ERROR(f"Usuario no encontrado: {o['user']}"))
                return
            qs = qs.filter(usuarios=u)
        if o["rit"]:
            qs = qs.filter(rit__iexact=o["rit"].strip())  # causa puntual: ignora el filtro de estado
        elif o["status"] != "all":
            qs = qs.filter(status=o["status"])
        if not o["force"]:
            qs = qs.exclude(status=Causa.Status.READY)
        causas = list(qs[: o["max"]] if o["max"] else qs)
        total = len(causas)
        self.stdout.write(f"Causas a cargar (baseline, SIN notificar): {total}")
        if not total:
            return

        embedder = None
        if not o["no_ingest"]:
            from apps.llm.embeddings import LocalEmbeddingProvider
            embedder = LocalEmbeddingProvider()  # se comparte entre hilos

        # headless: --headless fuerza oculto, --headful fuerza visible, si no → setting (visible).
        headless_mode = True if o["headless"] else (False if o["headful"] else None)
        workers = max(1, o["concurrency"])
        if workers > 1:
            self.stdout.write(self.style.WARNING(
                f"Procesando {workers} causas EN PARALELO. Súbelo con cuidado: demasiada "
                "concurrencia puede hacer que PJUD te limite o bloquee. 2-4 es lo prudente."))

        ok = err = 0
        done = 0

        def process_one(causa):
            from django.db import connection
            try:
                d = os.path.join(str(settings.PDF_STORAGE_ROOT), str(causa.id))
                os.makedirs(d, exist_ok=True)
                from apps.scraping.service import scrape_and_ingest
                r = scrape_and_ingest(causa, download_dir=d, embedder=embedder,
                                      headless=headless_mode, ingest=embedder is not None,
                                      notify=False,  # ← baseline: NO notifica
                                      force_refresh=o["force"])  # --force = re-descarga + reproceso limpio
                if not r.found:
                    return False, f"{causa.rit}: {(r.error or 'sin datos en PJUD')[:300]}"
                # Reinicia el reloj de cadencia (1ª actualización pagada un intervalo después).
                from django.utils import timezone
                from apps.notifications.models import CausaUserSettings
                CausaUserSettings.objects.filter(causa=causa).update(last_billed_at=timezone.now())
                if o["bill"]:
                    self._bill(causa)
                return True, f"{causa.rit} — {causa.display_title}: OK ({len(r.historia)} trámites, {len(r.pdf_files)} PDFs)"
            except Exception as exc:  # noqa: BLE001
                return False, f"{causa.rit}: {exc}"
            finally:
                connection.close()  # cada hilo cierra su conexión a la BD

        def report(success, msg):
            nonlocal ok, err, done
            done += 1
            if success:
                ok += 1
                self.stdout.write(f"  [{done}/{total}] {msg}")
            else:
                err += 1
                self.stdout.write(self.style.WARNING(f"  [{done}/{total}] {msg}"))

        if workers == 1:
            for i, causa in enumerate(causas, 1):
                report(*process_one(causa))
                if o["delay"] and i < total:
                    time.sleep(o["delay"])
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = []
                for causa in causas:
                    futures.append(ex.submit(process_one, causa))
                    if o["delay"]:
                        time.sleep(o["delay"])  # escalona los arranques
                for fut in as_completed(futures):
                    report(*fut.result())

        self.stdout.write(self.style.SUCCESS(
            f"Listo. baseline OK={ok}, con problemas={err}. "
            "Las actualizaciones futuras (update_due_causas) ya detectan y notifican trámites nuevos."))

    def _bill(self, causa):
        from apps.accounts.services import get_or_create_primary_org
        from apps.billing.services import charge
        for u in causa.usuarios.all():
            try:
                charge(get_or_create_primary_org(u), "causa_onboarding", 1, ref=f"causa:{causa.id}",
                       details={"user_id": u.id, "baseline": True, "rit": causa.rit})
            except Exception:  # noqa: BLE001
                pass
