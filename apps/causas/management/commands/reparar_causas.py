"""Repara causas mal mapeadas por la importación con IA: corte/tribunal de TEXTO LIBRE
(que PJUD no reconoce, ej. corte «—») → CATÁLOGO OFICIAL, deduciendo la corte desde el
nombre del tribunal. Deja las reparadas en estado 'new' para reprocesarlas.

Uso:
  python manage.py reparar_causas --dry-run                 # ver qué haría (no cambia nada)
  python manage.py reparar_causas                            # repara las que están en 'error'
  python manage.py reparar_causas --status all --user x@y.cl # todas las del usuario
"""
from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction


class Command(BaseCommand):
    help = "Mapea corte/tribunal de causas importadas (texto libre) al catálogo oficial de PJUD."

    def add_arguments(self, parser):
        parser.add_argument("--status", default="error", help="error | new | all (por defecto: error)")
        parser.add_argument("--user", default="", help="Email: solo causas seguidas por ese usuario.")
        parser.add_argument("--rit", default="", help="RIT exacto (ej C-3680-2017).")
        parser.add_argument("--dry-run", action="store_true", help="Solo muestra; no modifica.")
        parser.add_argument("--keep-status", action="store_true", help="No reiniciar a 'new' las reparadas.")

    def handle(self, *args, **o):
        from apps.causas.models import Causa
        from apps.causas.catalog_match import find_official_tribunal
        from apps.causas.follow import follow_causa

        qs = Causa.objects.select_related("competencia", "corte", "tribunal", "libro_tipo").order_by("id")
        if o["status"] != "all":
            qs = qs.filter(status=o["status"])
        if o["rit"]:
            qs = qs.filter(rit__iexact=o["rit"].strip())
        if o["user"]:
            from django.contrib.auth import get_user_model
            u = get_user_model().objects.filter(email=o["user"].strip().lower()).first()
            if not u:
                self.stderr.write(self.style.ERROR(f"Usuario no encontrado: {o['user']}"))
                return
            qs = qs.filter(usuarios=u)

        causas = list(qs)
        self.stdout.write(f"Causas a revisar: {len(causas)}")
        fixed = merged = skipped = unmatched = 0
        reset = not o["keep_status"]

        for c in causas:
            corte_ok = bool(c.corte and (c.corte.nombre or "").startswith("C.A."))
            if corte_ok:
                skipped += 1
                continue
            off = find_official_tribunal(c.competencia, c.tribunal.nombre if c.tribunal else "")
            if off is None:
                unmatched += 1
                self.stdout.write(self.style.WARNING(
                    f"  {c.rit}: no pude mapear el tribunal «{c.tribunal.nombre if c.tribunal else '—'}» "
                    "→ revísala a mano (Agregar causa con el catálogo)."))
                continue
            if o["dry_run"]:
                fixed += 1
                self.stdout.write(f"  [dry] {c.rit}: «{c.corte.nombre if c.corte else '—'}» → "
                                  f"{off.corte.nombre} / {off.nombre}")
                continue
            c.corte, c.tribunal = off.corte, off
            if reset:
                c.status = Causa.Status.NEW
            try:
                with transaction.atomic():
                    c.save()
                fixed += 1
                self.stdout.write(self.style.SUCCESS(f"  {c.rit}: → {off.corte.nombre} / {off.nombre}"))
            except IntegrityError:
                # ya existía la causa con la llave oficial → fusiona seguidores y borra la rota.
                dup = (Causa.objects.filter(competencia=c.competencia, corte=off.corte, tribunal=off,
                                            libro_tipo=c.libro_tipo, rol=c.rol, anio=c.anio)
                       .exclude(pk=c.pk).first())
                if not dup:
                    unmatched += 1
                    self.stdout.write(self.style.WARNING(f"  {c.rit}: colisión sin duplicado; omitida."))
                    continue
                for usr in list(c.usuarios.all()):
                    follow_causa(usr, dup)
                c.delete()
                merged += 1
                self.stdout.write(self.style.SUCCESS(f"  {c.rit}: fusionada con causa existente #{dup.id}."))

        msg = (f"Listo. reparadas={fixed} fusionadas={merged} sin_cambio={skipped} "
               f"sin_mapear={unmatched}.")
        if not o["dry_run"] and (fixed or merged):
            msg += " Reprocesa con: baseline_causas --status new  (o 'Procesar PJUD' en la app)."
        self.stdout.write(self.style.SUCCESS(msg))
