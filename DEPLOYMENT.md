# Despliegue — asistente-legal-cl

Guía operativa para poner la app en producción. Cubre las dos piezas del diseño
(**web** en la nube + **worker** on-premise) y el **cron** de tareas recurrentes.

---

## 0. Topología de base de datos — elige una

| Opción | Cómo | Para qué |
|---|---|---|
| **A. Un solo nodo (piloto)** | Todo en un host (on-premise o una VM), Postgres+pgvector local, `CHAT_ASYNC=False`. El chat responde *inline*; no necesitas worker separado. | Lo más simple. Arranca hoy. |
| **B. Web + worker, BD compartida** | Web en Azure App Service y worker on-premise, ambos contra **el mismo** Postgres (el de on-premise, alcanzable por la nube vía túnel/VPN privado). `CHAT_ASYNC=True`. | Escalar el cómputo pesado (scraping/embeddings) al worker, manteniendo la BD on-premise. |
| **C. Split real (futuro)** | BD operacional en la nube (auth/billing/jobs/conversaciones) + BD privada on-premise (causas/PDFs/RAG), con *DB routing*. La nube **no** accede a los datos legales; el worker recibe jobs y devuelve resultados por HTTP saliente (ya implementado). | Máxima privacidad. Requiere agregar el router de BD (pendiente). |

> El **canal** del split (cola de Jobs + long-poll saliente + outbox) ya está implementado;
> lo que falta para la opción **C** es el *router* que separe los modelos en dos bases.
> Hoy el código usa una sola BD (`default`), así que A y B funcionan tal cual.

---

## 1. Requisitos

- Python 3.12, PostgreSQL 14+ con extensión **pgvector**.
- (Worker) **Google Chrome instalado** — el scraper usa el Chrome real del sistema
  (`SCRAPER_BROWSER_CHANNEL=chrome`) porque PJUD bloquea el Chromium de Playwright.
  Igual conviene `python -m playwright install chromium` como respaldo.
- (Worker) **Tesseract OCR** para leer PDF escaneados / fechas en imágenes:
  - macOS: `brew install tesseract tesseract-lang`
  - Debian/Ubuntu: `sudo apt-get install -y tesseract-ocr tesseract-ocr-spa`
  - Verifica el idioma español: `tesseract --list-langs` debe incluir `spa`.
- Claves: `ANTHROPIC_API_KEY` y/o `OPENAI_API_KEY`.

## 2. Variables de entorno (`.env`)

```bash
DJANGO_SECRET_KEY=...                 # genera uno seguro
DJANGO_DEBUG=false
ALLOWED_HOSTS=tu-dominio.cl,xxx.azurewebsites.net

POSTGRES_DB=asistente_legal
POSTGRES_USER=asistente
POSTGRES_PASSWORD=...
POSTGRES_HOST=...                     # host de la BD (privado)
POSTGRES_PORT=5432

ANTHROPIC_API_KEY=...
LLM_DEFAULT_PROVIDER=anthropic

# Chat asíncrono (opción B/C). En opción A déjalo en false.
CHAT_ASYNC=true
WORKER_API_TOKEN=...                  # secreto compartido web↔worker (rota en Key Vault)
WORKER_HEARTBEAT_MAX_AGE=120          # seg sin latido → se bloquean preguntas

# Email (verificación + digests + avisos de agenda)
EMAIL_HOST_USER=...                   # si está vacío, los correos van a consola (dev)
EMAIL_HOST_PASSWORD=...
DEFAULT_FROM_EMAIL=no-reply@tu-dominio.cl
APP_BASE_URL=https://tu-dominio.cl    # enlaces en correos (ej. "Ver mi agenda")

PDF_STORAGE_ROOT=/datos/pjud          # carpeta on-premise para los PDFs
```

## 3. Web (Azure App Service)

```bash
pip install -r requirements/base.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_catalog                 # juzgados de Chile (una vez)
python manage.py seed_terms                    # textos legales (una vez)
python manage.py seed_tariffs                  # precios de referencia (editables)
python manage.py createsuperuser               # superadmin de plataforma
# servir con ASGI:
uvicorn config.asgi:application --host 0.0.0.0 --port 8000
```

> El long-poll del chat necesita timeouts holgados: `LONGPOLL_HOLD_SECONDS` (30) < 230s
> del App Service. No requiere WebSockets.

## 4. Worker (on-premise, opción B/C)

Corre **donde están los datos** (Chile): hace scraping, embeddings locales, retrieval y
orquesta el chat llamando al LLM hacia afuera. Solo necesita salida HTTP a la nube.

```bash
pip install -r requirements/worker.txt
python -m playwright install chromium
python manage.py run_worker --api https://tu-app.azurewebsites.net
```

El worker: pide jobs por long-poll (`/api/jobs/next`), procesa (`chat_answer`,
`scrape_causa`) y devuelve el resultado (`/api/jobs/{id}/result`). Cada poll emite un
**latido**; si deja de latir, el web bloquea nuevas preguntas con un mensaje claro.

> **Navegador VISIBLE (importante):** PJUD detecta/bloquea el navegador *headless*, así que
> el scraping corre con interfaz **visible** (`SCRAPER_HEADLESS=false`, valor por defecto).
> En un servidor on-premise **sin pantalla**, dale un display virtual con **Xvfb**:
> ```bash
> sudo apt-get install -y xvfb
> xvfb-run -a python manage.py run_worker --api https://tu-app.azurewebsites.net
> xvfb-run -a python manage.py baseline_causas --user abogado@x.cl
> ```
> En un equipo con escritorio (tu Mac), abre la ventana del navegador directamente.

## 5. Cron (tareas recurrentes)

Corre estos en el **worker on-premise** (tienen acceso a la BD y a PJUD). Ejemplo crontab:

```cron
# Actualiza y cobra las causas según la cadencia de cada usuario (06:00)
0 6 * * *   cd /app && python manage.py update_due_causas --ingest

# Envía los digests por correo pendientes (cada 2 horas, respeta el anti-spam)
0 */2 * * * cd /app && python manage.py send_digests

# Avisos de agenda: fechas próximas según la anticipación de cada usuario (07:00)
0 7 * * *   cd /app && python manage.py enviar_avisos_agenda
```

> `update_due_causas` deduplica el scraping (una causa se procesa una vez) y cobra a cada
> seguidor según su frecuencia. `send_digests` agrupa novedades por usuario.
> `enviar_avisos_agenda` manda un correo por usuario con sus fechas próximas (audiencias,
> comparendos, remates…) y cobra `agenda_reminder` solo al enviar; córrelo 1 vez/día.
> Las fechas se detectan solas al procesar cada causa (OCR incluido) y entran a la agenda
> de cada seguidor que la tenga activada.

## 6. Verificación post-despliegue

- [ ] `python manage.py check --deploy` sin errores críticos.
- [ ] Registro + verificación de correo funciona (revisa SMTP).
- [ ] Agregar/Importar causa → Procesar PJUD trae datos reales.
- [ ] Chat responde citando fuentes; en modo async, el indicador "Pensando…" y la
      reanudación tras F5 funcionan.
- [ ] (async) Apaga el worker → el chat bloquea con "on-premise sin conexión".
- [ ] Facturación refleja consumos; el superadmin ve y administra todas las causas.
