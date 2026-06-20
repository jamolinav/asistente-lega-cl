"""Migración de ESQUEMA: Causa pasa a llave única GLOBAL (sin organización).

Va después de la deduplicación de datos (0002) y solo contiene DDL, en su propia
transacción, para evitar el error de PostgreSQL "cannot CREATE INDEX … pending
trigger events".
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("causas", "0002_dedupe_causas_global"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="causa",
            name="uniq_causa_por_org",
        ),
        migrations.RemoveIndex(
            model_name="causa",
            name="causas_caus_organiz_b4b4cc_idx",
        ),
        migrations.RemoveIndex(
            model_name="causa",
            name="causas_caus_organiz_40792e_idx",
        ),
        migrations.AlterField(
            model_name="causa",
            name="organization",
            field=models.ForeignKey(
                help_text="Org que creó el registro (informativo). El acceso es por `usuarios`.",
                on_delete=django.db.models.deletion.CASCADE,
                related_name="causas",
                to="accounts.organization",
            ),
        ),
        migrations.AddIndex(
            model_name="causa",
            index=models.Index(fields=["rit"], name="causas_caus_rit_da3ced_idx"),
        ),
        migrations.AddIndex(
            model_name="causa",
            index=models.Index(fields=["status"], name="causas_caus_status_792e5d_idx"),
        ),
        migrations.AddConstraint(
            model_name="causa",
            constraint=models.UniqueConstraint(
                fields=("competencia", "corte", "tribunal", "libro_tipo", "rol", "anio"),
                name="uniq_causa_global",
            ),
        ),
    ]
