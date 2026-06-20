"""Genera el correo de novedades (formato v2, con análisis IA) de una causa y lo manda a
REVISIÓN (a un admin) o lo guarda como HTML para previsualizar — sin notificar al usuario.

Replica el flujo de v1 (enviar el correo de un usuario común a un admin para revisión previa)
pero con el digest HTML profesional + análisis IA de v2.

Uso:
  # previsualiza en archivo (sin enviar): toma los trámites desde una fecha
  python manage.py previsualizar_correo --rit C-12845-2024 --user e.tobar1996@gmail.com --desde 16/06/2026 --out /tmp/correo.html
  # envía a un admin para revisión (los últimos 5 trámites)
  python manage.py previsualizar_correo --rit C-3490-2020 --user e.tobar1996@gmail.com --to admin@estudio.cl
"""
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Genera el correo v2 (HTML + IA) de una causa y lo envía a revisión o lo guarda."

    def add_arguments(self, parser):
        parser.add_argument("--rit", required=True, help="RIT de la causa, ej C-12845-2024.")
        parser.add_argument("--user", default="", help="Usuario dueño del digest (nombre + alcance).")
        parser.add_argument("--desde", default="", help="Fecha dd/mm/aaaa: incluye trámites desde esa fecha.")
        parser.add_argument("--ultimos", type=int, default=5, help="Si no usas --desde, toma los últimos N trámites.")
        parser.add_argument("--to", default="", help="Correo del admin para enviar a revisión.")
        parser.add_argument("--out", default="", help="Ruta para guardar el HTML (previsualización).")
        parser.add_argument("--no-ai", action="store_true", help="No correr análisis IA (más rápido, sin costo).")

    def handle(self, *args, **o):
        from apps.notifications.preview import generar_correo_v2

        res = generar_correo_v2(o["rit"], user_email=o["user"], desde=o["desde"],
                                ultimos=o["ultimos"], no_ai=o["no_ai"])
        if res is None:
            raise CommandError(f"No encontré la causa {o['rit']} en v2.")
        if res["n"] == 0:
            raise CommandError("No hay trámites que incluir (ajusta --desde o --ultimos).")

        self.stdout.write(f"Causa {res['causa'].rit} — {res['causa'].caratulado or ''}: "
                          f"{res['n']} trámite(s) en el correo.")
        if o["out"]:
            with open(o["out"], "w", encoding="utf-8") as fh:
                fh.write(res["html"])
            self.stdout.write(self.style.SUCCESS(f"HTML guardado en {o['out']} (ábrelo en el navegador)."))
        if o["to"]:
            from django.core.mail import EmailMultiAlternatives
            msg = EmailMultiAlternatives(f"[Revisión] {res['subject']}", res["text"], None, [o["to"].strip()])
            msg.attach_alternative(res["html"], "text/html")
            msg.send(fail_silently=False)
            self.stdout.write(self.style.SUCCESS(f"Correo de revisión enviado a {o['to']}."))
        if not o["out"] and not o["to"]:
            self.stdout.write(self.style.WARNING("Nada que hacer: usa --out para guardar o --to para enviar a revisión."))
