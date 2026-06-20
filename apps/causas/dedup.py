"""Deduplicación de causas hacia el modelo GLOBAL compartido.

En el modelo nuevo la causa es única por llave natural (competencia, corte,
tribunal, libro, rol, año) sin organización: una sola causa por RIT, seguida por
varios usuarios. Si veníamos del modelo por-organización pueden existir registros
duplicados del mismo RIT (uno por org). Esta función los FUSIONA:

- conserva la causa "mejor" (más avanzada / con más datos),
- fusiona los seguidores (M2M usuarios),
- reasigna TODOS los hijos (FK inversas: cuadernos, litigantes, RAG, conversaciones,
  notificaciones…) respetando restricciones de unicidad (user, causa),
- borra las duplicadas.

Idempotente: si no hay duplicados, no hace nada. La usa la migración 0002 y el
comando `dedupe_causas`.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone as _tz

_EPOCH = datetime(1900, 1, 1, tzinfo=_tz.utc)
_STATUS_RANK = {"ready": 5, "processing": 4, "pending": 3, "new": 2, "no_info": 1, "error": 0}


def _unique_partner(model, causa_field: str):
    """Si el modelo tiene un unique de exactamente 2 campos {causa, X}, devuelve X."""
    meta = model._meta
    groups = [tuple(ut) for ut in getattr(meta, "unique_together", ())]
    for c in getattr(meta, "constraints", ()):
        fields = getattr(c, "fields", None)
        if fields:
            groups.append(tuple(fields))
    for g in groups:
        if len(g) == 2 and causa_field in g:
            return next(f for f in g if f != causa_field)
    return None


def dedupe_global_causas(apps=None, *, verbose=False) -> int:
    """Fusiona causas duplicadas por llave natural global. Devuelve cuántas borró."""
    if apps is not None:
        Causa = apps.get_model("causas", "Causa")
    else:
        from django.apps import apps as global_apps
        Causa = global_apps.get_model("causas", "Causa")

    groups: dict[tuple, list] = defaultdict(list)
    for c in Causa.objects.all().order_by("id"):
        key = (c.competencia_id, c.corte_id, c.tribunal_id, c.libro_tipo_id, c.rol, c.anio)
        groups[key].append(c)

    related = [r for r in Causa._meta.related_objects if not r.many_to_many]
    merged = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        keep = max(members, key=lambda c: (_STATUS_RANK.get(c.status, 0),
                                           c.last_updated_at or _EPOCH, -c.pk))
        dups = [c for c in members if c.pk != keep.pk]
        keep_users = set(keep.usuarios.values_list("id", flat=True))
        for d in dups:
            for uid in d.usuarios.values_list("id", flat=True):
                if uid not in keep_users:
                    keep.usuarios.add(uid)
                    keep_users.add(uid)
            for rel in related:
                M = rel.related_model
                fname = rel.field.name
                partner = _unique_partner(M, fname)
                if partner:
                    pa = M._meta.get_field(partner).attname  # ej. user_id
                    existing = set(M.objects.filter(**{fname: keep}).values_list(pa, flat=True))
                    for row in M.objects.filter(**{fname: d}):
                        if getattr(row, pa) in existing:
                            row.delete()
                        else:
                            setattr(row, fname, keep)
                            row.save(update_fields=[rel.field.attname])
                            existing.add(getattr(row, pa))
                else:
                    M.objects.filter(**{fname: d}).update(**{rel.field.attname: keep.pk})
            if verbose:
                print(f"  fusionada causa #{d.pk} → #{keep.pk} ({keep.rit})")
            d.delete()
            merged += 1
    return merged
