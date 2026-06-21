"""Actualiza y COBRA las causas según la cadencia de cada seguidor. Programar por cron.

Cada seguidor paga su actualización según SU frecuencia; el scrape se hace una sola vez
por causa (deduplicado). Uso:
  python manage.py update_due_causas --max 20 [--dry-run] [--ingest] [--no-bill] [--no-scrape]
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Procesa y cobra las causas pendientes de actualización (cadencia por usuario)."

    def add_arguments(self, parser):
        parser.add_argument("--max", type=int, default=20)
        parser.add_argument("--user", default="", help="Email: solo las causas de ese usuario.")
        parser.add_argument("--force", action="store_true",
                            help="Ignora la cadencia y revisa TODAS las causas ahora (chequeo bajo demanda).")
        parser.add_argument("--dry-run", action="store_true", help="No scrapea ni cobra; solo lista.")
        parser.add_argument("--ingest", action="store_true", help="Reindexa PDFs (embeddings locales).")
        parser.add_argument("--no-bill", action="store_true", help="No cobra (solo actualiza).")
        parser.add_argument("--no-scrape", action="store_true", help="No scrapea (solo cobra lo ya fresco).")
        parser.add_argument("--shard", default="",
                            help="Reparte entre procesos: i/N (ej. corre 0/2 y 1/2 en terminales aparte).")
        parser.add_argument("--session-batch", type=int, default=None,
                            help="Causas por navegador antes de reciclarlo (default SCRAPER_SESSION_BATCH=10).")
        parser.add_argument("--no-session", action="store_true",
                            help="Un navegador por causa (sin reuso); más lento, para depurar.")
        parser.add_argument("--no-urgent-flush", action="store_true",
                            help="No enviar al instante los avisos urgentes detectados (irán en el resumen).")
        parser.add_argument("--loop", action="store_true",
                            help="Corre en bucle (worker continuo) en vez de una sola pasada.")
        parser.add_argument("--loop-delay", type=int, default=1800,
                            help="Segundos de espera entre pasadas en --loop (default 1800 = 30 min).")
        parser.add_argument("--min-refresh", type=int, default=0,
                            help="No re-revisar una causa vista hace menos de N segundos (anti-martilleo; "
                                 "útil con --loop --force para detección rápida sin saturar PJUD).")

    def handle(self, *args, **o):
        from apps.causas.cadence import run_due_updates

        user = None
        if o["user"]:
            from django.contrib.auth import get_user_model
            user = get_user_model().objects.filter(email=o["user"].strip().lower()).first()
            if not user:
                self.stderr.write(self.style.ERROR(f"Usuario no encontrado: {o['user']}"))
                return

        embedder = None
        if o["ingest"] and not o["dry_run"] and not o["no_scrape"]:
            from apps.llm.embeddings import LocalEmbeddingProvider
            embedder = LocalEmbeddingProvider()

        def run_once():
            res = run_due_updates(
                max_causas=o["max"], dry_run=o["dry_run"], user=user, force=o["force"],
                do_scrape=not o["no_scrape"], do_bill=not o["no_bill"], embedder=embedder,
                reporter=lambda m: self.stdout.write(m),
                shard=o["shard"] or None, session_batch=o["session_batch"],
                use_session=not o["no_session"], min_refresh_seconds=(o["min_refresh"] or None),
            )
            self.stdout.write(self.style.SUCCESS(
                "Cadencia: "
                f"causas={res['causas']} scrapeadas={res['scraped']} "
                f"fallo_scrape={res['scrape_failed']} cobros={res['charged']} "
                f"sin_saldo={res['skipped_credit']} no_refrescadas={res['not_refreshed']}"
            ))
            # Avisos URGENTES al instante: tras detectar, se envían de inmediato a quien lo activó
            # (el resto espera al resumen programado). Idempotente: solo toma los 'pending' urgentes.
            if not o["dry_run"] and not o["no_urgent_flush"]:
                try:
                    from apps.notifications.service import flush_urgent_notifications
                    n_urg = flush_urgent_notifications()
                    if n_urg:
                        self.stdout.write(self.style.SUCCESS(f"Avisos urgentes enviados de inmediato: {n_urg}"))
                except Exception as exc:  # noqa: BLE001
                    self.stderr.write(f"(flush de urgentes omitido: {exc})")
            return res

        if not o["loop"]:
            run_once()
            return

        import time
        delay = max(60, o["loop_delay"])  # piso de 60s para no martillar
        self.stdout.write(self.style.WARNING(
            f"Modo continuo (--loop): pasada cada {delay}s. Ctrl-C para salir."))
        n = 0
        try:
            while True:
                n += 1
                self.stdout.write(self.style.HTTP_INFO(f"── Pasada #{n} ──"))
                run_once()
                time.sleep(delay)
        except KeyboardInterrupt:
            self.stdout.write(self.style.SUCCESS("\nLoop detenido."))
