"""Crea una organización + causa de demo para empezar a chatear de inmediato.

Uso: python manage.py seed_demo --email tu@correo.cl
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Arma org + causa demo (con litigantes y trámites) para un usuario."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--org", default="Estudio Demo")

    def handle(self, *args, **opts):
        from django.contrib.auth import get_user_model
        from apps.accounts.services import get_or_create_primary_org
        from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal
        from apps.causas.models import Causa, Cuaderno, Historia, Litigante

        U = get_user_model()
        user = U.objects.get(email__iexact=opts["email"])
        org = get_or_create_primary_org(user)

        comp, _ = Competencia.objects.get_or_create(codigo="civil", defaults={"nombre": "Civil"})
        corte, _ = Corte.objects.get_or_create(competencia=comp, pjud_value="16",
                                               defaults={"nombre": "C.A. de Santiago"})
        trib, _ = Tribunal.objects.get_or_create(competencia=comp, corte=corte, pjud_value="192",
                                                 defaults={"nombre": "1º Juzgado Civil de Santiago"})
        libro, _ = LibroTipo.objects.get_or_create(competencia=comp, pjud_value="C", defaults={"nombre": "C"})

        causa, _ = Causa.objects.get_or_create(
            organization=org, competencia=comp, corte=corte, tribunal=trib, libro_tipo=libro,
            rol=13703, anio=2025,
            defaults={"caratulado": "PÉREZ con EMPRESA X", "status": "ready", "etapa": "Tramitación"})
        causa.usuarios.add(user)

        if not causa.litigantes.exists():
            Litigante.objects.create(causa=causa, participante="demandante", rut="11.111.111-1",
                                     nombre_razon_social="Juan Pérez")
            Litigante.objects.create(causa=causa, participante="demandado", rut="76.000.000-0",
                                     nombre_razon_social="Empresa X SpA")
            cuad = Cuaderno.objects.create(causa=causa, nombre="1 - Principal")
            Historia.objects.create(cuaderno=cuad, folio="1", tramite="Escrito",
                                    desc_tramite="Ingreso demanda", fec_tramite="30/09/2025", etapa="Inicio")
            Historia.objects.create(cuaderno=cuad, folio="2", tramite="Resolución",
                                    desc_tramite="Acoge a tramitación", fec_tramite="05/10/2025", etapa="Tramitación")

        self.stdout.write(self.style.SUCCESS(
            f"Demo lista → org='{org.name}', causa_id={causa.id} ({causa.rit})."))
        self.stdout.write(f"Inicia sesión con {user.email}, ve a Chat y elige la causa en el selector.")
        self.stdout.write(f"Para RAG real: python manage.py ingest_causa_pdfs --causa-id {causa.id} --dir <carpeta_pdfs>")
