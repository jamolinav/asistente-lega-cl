"""Envía los digests de notificaciones pendientes. Programar por cron/scheduler.
Uso: python manage.py send_digests"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Envía los resúmenes (digests) de notificaciones pendientes por correo."

    def handle(self, *args, **opts):
        from apps.notifications.service import send_pending_digests
        n = send_pending_digests()
        self.stdout.write(self.style.SUCCESS(f"Digests enviados: {n}"))
