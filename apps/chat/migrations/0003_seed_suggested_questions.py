"""Siembra preguntas sugeridas por defecto (editables/desactivables luego desde el admin)."""
from django.db import migrations

DEFAULTS = [
    # (texto, alcance, orden)
    ("¿Cuál es el estado actual de esta causa?", "causa", 10),
    ("¿Hay alguna audiencia o plazo próximo?", "causa", 20),
    ("Resume los últimos movimientos de la causa.", "causa", 30),
    ("Explícame en lenguaje simple el último trámite.", "causa", 40),
    ("¿Qué debería tener presente o qué plazos me corren?", "causa", 50),
    ("¿En qué causas puedes ayudarme?", "general", 10),
    ("¿Qué tipo de preguntas puedo hacerte?", "general", 20),
]


def seed(apps, schema_editor):
    SuggestedQuestion = apps.get_model("chat", "SuggestedQuestion")
    for text, scope, order in DEFAULTS:
        SuggestedQuestion.objects.get_or_create(
            text=text, defaults={"scope": scope, "order": order, "is_active": True})


def unseed(apps, schema_editor):
    SuggestedQuestion = apps.get_model("chat", "SuggestedQuestion")
    SuggestedQuestion.objects.filter(text__in=[d[0] for d in DEFAULTS]).delete()


class Migration(migrations.Migration):
    dependencies = [("chat", "0002_suggestedquestion")]
    operations = [migrations.RunPython(seed, unseed)]
