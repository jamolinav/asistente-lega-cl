"""Envía los recordatorios de agenda que correspondan hoy. Programar por cron (1 vez/día).

Un correo por usuario (agrupa sus eventos próximos según los días de anticipación que
configuró) y un cobro `agenda_reminder` por correo enviado. Solo cobra/avisa al enviar.

Uso:
  python manage.py enviar_avisos_agenda                 # envía y cobra
  python manage.py enviar_avisos_agenda --dry-run       # solo muestra qué enviaría
  python manage.py enviar_avisos_agenda --no-bill       # envía sin cobrar (pruebas)
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Envía recordatorios de agenda por correo (cobra agenda_reminder al enviar)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="No envía ni cobra; solo lista.")
        parser.add_argument("--no-bill", action="store_true", help="Envía sin cobrar (pruebas).")
        parser.add_argument("--no-email", action="store_true", help="No envía correo (solo marca/cobra).")

    def handle(self, *args, **o):
        from apps.causas.agenda import enviar_avisos

        res = enviar_avisos(dry_run=o["dry_run"], do_bill=not o["no_bill"], do_email=not o["no_email"])
        modo = " [DRY-RUN]" if o["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(
            f"Agenda{modo}: usuarios={res['usuarios']} correos={res['correos']} "
            f"eventos={res['eventos']} sin_saldo={res['sin_saldo']}"))
