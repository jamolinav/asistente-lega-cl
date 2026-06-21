# Comandos disponibles — asistente·legal

Todos se ejecutan con `python manage.py <comando> [opciones]` desde la raíz del proyecto (con el
entorno virtual activo). Agrega `-h` a cualquiera para ver su ayuda: `python manage.py baseline_causas -h`.

Índice:
- [Puesta en marcha](#puesta-en-marcha)
- [Procesar causas (PJUD)](#procesar-causas-pjud)
- [Fechas / Agenda](#fechas--agenda)
- [Notificaciones / Correos](#notificaciones--correos)
- [Auditoría y mantención](#auditoría-y-mantención)
- [Worker / despliegue](#worker--despliegue)
- [Receta: revisar un usuario de punta a punta](#receta-revisar-un-usuario-de-punta-a-punta)

---

## Puesta en marcha

| Comando | Para qué | Opciones clave |
|---|---|---|
| `seed_catalog` | Carga el catálogo oficial de PJUD (cortes, tribunales, libros). **Correr una vez.** | `--file <ruta.json>` (por defecto `apps/catalog/data/catalog_v1.json`) |
| `seed_tariffs` | Crea/actualiza las tarifas de los servicios (precios de referencia). | `--update` (pisa las personalizadas con los valores de referencia) |
| `seed_terms` | Carga los textos legales (términos, privacidad, descargo). Reejecutar refresca. | — |
| `createsuperuser` | Crea el superadministrador de la plataforma (comando Django). | — |
| `seed_demo` | Carga datos de demostración para un usuario. | `--email tu@correo.cl` `--org "Nombre"` |

```bash
python manage.py seed_catalog
python manage.py seed_tariffs
python manage.py seed_terms
python manage.py createsuperuser
```

---

## Procesar causas (PJUD)

| Comando | Para qué | Opciones clave |
|---|---|---|
| `baseline_causas` | **Carga inicial**: procesa causas por primera vez (trae todo de PJUD) **sin notificar**. Reinicia el reloj de cadencia. | `--user <email>` · `--rit C-6129-2022` (una causa) · `--status new\|all\|error\|no_info` · `--max N` · `--concurrency N` (en paralelo, 2-4 prudente) · `--delay seg` · `--force` (reprocesa aunque esté lista) · `--no-ingest` (solo metadatos, no indexa PDFs) · `--headful` / `--headless` · `--bill` (cobra el alta) |
| `update_due_causas` | **Actualización por cadencia**: scrapea las causas que toca, cobra a cada seguidor según SU frecuencia y **detecta+notifica trámites nuevos**. Reusa un navegador entre causas (lo recicla cada N) y muestra el avance por causa. Programar por cron. | `--user <email>` · `--force` (ignora la cadencia: revisa TODAS ahora) · `--max N` (0 = sin límite) · `--dry-run` · `--ingest` · `--no-bill` · `--no-scrape` · `--shard i/N` (paralelo en terminales aparte, ej. `0/2` y `1/2`) · `--session-batch N` (causas por navegador, default 10) · `--no-session` (un navegador por causa) |
| `reparar_causas` | Mapea corte/tribunal de causas importadas con IA (texto libre) al **catálogo oficial**, deduciendo la corte del tribunal. Deja en `new` para reprocesar. | `--status error\|new\|all` · `--user <email>` · `--rit ...` · `--dry-run` · `--keep-status` |
| `add_causa` | Agrega una causa por línea de comando (textos exactos del combobox de PJUD). | `--email` `--corte` `--tribunal` `--tipo` `--rol` `--anio` |
| `ingest_causa_pdfs` | Reindexa al RAG los PDFs de una causa ya descargados (sin scrapear). | `--causa-id N` `--dir <carpeta>` |
| `dedupe_causas` | Fusiona causas duplicadas por RIT (normalmente lo hace la migración 0002). | — |
| `pjud_options` | Lista las opciones reales de los combobox de PJUD (corte → tribunales). Diagnóstico. | `--corte "C.A. de Santiago"` · `--headful` |

```bash
# Procesar todas las causas nuevas de un usuario, de a 2 en paralelo:
python manage.py baseline_causas --user abogado@x.cl --concurrency 2

# Reprocesar una causa puntual (trae de nuevo todo, incl. los PDF):
python manage.py baseline_causas --rit C-6129-2022 --force --max 1
```

---

## Fechas / Agenda

| Comando | Para qué | Opciones clave |
|---|---|---|
| `detectar_fechas` | Detecta fechas de audiencia/comparendo/remate en los **PDF ya descargados** (OCR + recorte), **sin re-scrapear PJUD**. Alimenta la agenda (si está activa). **No consume tokens.** | `--rit C-6129-2022` · `--user <email>` · `--max N` |
| `enviar_avisos_agenda` | Envía los **recordatorios de agenda** (fechas próximas) según la anticipación de cada usuario. Cobra `agenda_reminder` solo al enviar. Programar por cron (1×/día). | `--dry-run` · `--no-bill` · `--no-email` |

```bash
python manage.py detectar_fechas --user abogado@x.cl
python manage.py enviar_avisos_agenda --dry-run   # ver qué avisaría
```

---

## Notificaciones / Correos

| Comando | Para qué | Opciones clave |
|---|---|---|
| `send_digests` | Envía los **digests** (resúmenes HTML) de notificaciones pendientes por correo, respetando el anti-spam. Programar por cron. | — |
| `previsualizar_correo` | Genera el correo de novedades de una causa (con análisis IA) y lo **guarda en HTML** o lo **manda a un admin para revisión** (sin notificar al usuario). | `--rit ...` · `--user <email>` · `--desde dd/mm/aaaa` (trámites desde esa fecha) · `--ultimos N` · `--to admin@x.cl` (enviar a revisión) · `--out archivo.html` · `--no-ai` |
| `comparar_correo` | Pone **lado a lado** el correo real de v1 (de su Postgres) y el digest de v2, para comparar versiones. | `--rit ...` · `--desde ...` · `--v1-dsn "postgresql://…"` (o env `V1_DATABASE_URL`) · `--v1-sqlite <ruta>` · `--out archivo.html` · `--no-ai` |

```bash
# Previsualizar el correo de una causa en un archivo:
python manage.py previsualizar_correo --rit C-6129-2022 --user abogado@x.cl --desde 16/06/2026 --out reportes/correo.html

# Enviar a un admin para revisión previa:
python manage.py previsualizar_correo --rit C-6129-2022 --user abogado@x.cl --to admin@estudio.cl
```

---

## Auditoría y mantención

| Comando | Para qué | Opciones clave |
|---|---|---|
| `auditar_vs_v1` | Compara causas y trámites entre **v1** (Postgres/SQLite) y **v2** (BD actual). | `--v1-dsn` / env `V1_DATABASE_URL` (o `--v1-sqlite`) · `--user <email v2>` · `--v1-user <email/username v1>` · `--out auditoria.csv` |
| `limpiar_reportes` | Borra los **archivos de reporte/revisión** generados (CSV/HTML) para no dejar basura. **Por defecto solo muestra** (dry-run). | `--si` (borra de verdad) · `--runs N` (además borra registros de revisión `CausaUpdateRun` de > N días) |

```bash
python manage.py auditar_vs_v1 --user abogado@x.cl --v1-user etobar1996 --out reportes/auditoria.csv
python manage.py limpiar_reportes            # muestra qué borraría
python manage.py limpiar_reportes --si       # borra los reportes/revisiones
```

> Sugerencia: guarda los reportes en la carpeta `reportes/` (ya está en `.gitignore`), así
> `limpiar_reportes` los limpia de un solo lugar.

---

## Worker / despliegue

| Comando | Para qué | Opciones clave |
|---|---|---|
| `run_worker` | Worker on-premise: procesa Jobs desde la nube por long polling. | `--api <url>` (requerido) · `--wait seg` |

---

## Receta: revisar un usuario de punta a punta

Ejemplo: el usuario de las 29 causas (ajusta el correo). Procesar, detectar fechas y avisos:

```bash
# 1) Procesar/actualizar sus causas (sin notificar, de a 2 en paralelo)
python manage.py baseline_causas --user OTRO_USUARIO@correo.cl --concurrency 2

# 2) Detectar fechas de audiencia en los PDF descargados (alimenta la agenda; no gasta tokens)
python manage.py detectar_fechas --user OTRO_USUARIO@correo.cl

# 3) (El usuario activa su agenda en /causas/agenda/). Ver qué avisos saldrían:
python manage.py enviar_avisos_agenda --dry-run

# 4) Auditar contra v1 para confirmar paridad
python manage.py auditar_vs_v1 --user OTRO_USUARIO@correo.cl --v1-user USERNAME_V1 --out reportes/auditoria_otro.csv

# 5) Limpiar los reportes generados cuando termines de revisarlos
python manage.py limpiar_reportes --si
```

> En adelante, la operación normal es por **cron**: `update_due_causas` (actualiza+notifica),
> `send_digests` (envía digests) y `enviar_avisos_agenda` (recordatorios de agenda). Ver `DEPLOYMENT.md`.
