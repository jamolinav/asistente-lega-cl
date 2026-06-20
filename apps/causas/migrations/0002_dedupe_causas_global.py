"""Migración de DATOS: fusiona causas duplicadas (mismo RIT) hacia el modelo global.

Va separada de los cambios de ESQUEMA (0003) a propósito: en PostgreSQL no se puede
crear índices/constraints en la misma transacción que modifica filas (FK con triggers
diferidos → "pending trigger events"). Al ir en su propia migración, esta DML se
confirma antes de que 0003 ejecute la DDL.

Usa el registro REAL de modelos (no el histórico): al correr, la BD ya tiene todas las
tablas, y la fusión solo toca hijos cuando existen duplicados (BD ya poblada). En una
BD nueva no hay causas → no hace nada.
"""
from django.conf import settings
from django.db import migrations


def _dedupe(apps, schema_editor):
    from apps.causas.dedup import dedupe_global_causas
    dedupe_global_causas()  # registro real de modelos


def _noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("causas", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(_dedupe, _noop),
    ]
