# Datos de catálogo (seed)

Coloca aquí el export de la v1:

```bash
# en el proyecto v1 (ai-assist-attorney):
python manage.py dumpdata civil.Competencia civil.Corte civil.Tribunal civil.LibroTipo \
  --indent 2 -o catalog_v1.json
```

Luego, en este proyecto:

```bash
python manage.py seed_catalog --file apps/catalog/data/catalog_v1.json
```

El comando es idempotente (no duplica) y mapea `pjud_value = nombre` (el scraper
selecciona los combobox de PJUD por texto visible).
