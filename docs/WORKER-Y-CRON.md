# Worker y tareas programadas (cron) — operación on-premise

Estas piezas corren **on-premise** (donde hay Chrome real + salida a PJUD + acceso al Postgres del
VPS). Hoy: tu Mac. En un servidor sin pantalla: Linux + Xvfb.

> **No confundir** con los *workers de gunicorn* (`--workers 2` en `startup.sh`): esos son procesos
> **web** del App Service. Acá hablamos del **worker de jobs** (un proceso de fondo) y de los
> **comandos programados** por cron.

Requisitos on-prem (ver `requirements/worker.txt`): Python 3.12, **Google Chrome** instalado
(`SCRAPER_BROWSER_CHANNEL=chrome`), **Playwright** (`python -m playwright install chromium` de
respaldo), **Tesseract OCR** con español, claves LLM, y en el `.env`
`POSTGRES_HOST=51.79.73.93` (la BD del VPS) + `POSTGRES_SSLMODE=require` + `WORKER_API_TOKEN`
(idéntico al del App Service).

---

## 1. El worker (`run_worker`) — responde el chat y procesa jobs

**Qué hace:** proceso de fondo que le **pregunta a la web por trabajos pendientes** (long-poll a
`/api/jobs/next`), los ejecuta on-premise y devuelve el resultado. Cubre:

- **Chat asíncrono:** cuando alguien pregunta en la web (`CHAT_ASYNC=true`), el job lo toma el
  worker, hace RAG (retrieval del pgvector del VPS + **embeddings bge-m3 locales**) y llama al LLM.
  **Sin worker conectado → la web muestra "El servicio de análisis no está disponible (on-premise
  sin conexión)".** Por eso el chat se activa recién al levantar el worker.
- **Procesar PJUD desde la web:** el botón **"Procesar PJUD"** encola un job `scrape_causa` que el
  worker ejecuta **on-premise** (abre el navegador real, scrapea, indexa, cobra el procesamiento y
  dispara los avisos urgentes). Requiere **`SCRAPE_ASYNC=true`** en el App Service (en la nube no hay
  navegador ni salida a PJUD; sin esto el botón falla). En dev local (web = worker con Chrome) puede
  quedar inline con `SCRAPE_ASYNC=false`.

Cada poll emite un **heartbeat**; si deja de latir, la web bloquea preguntas/“Procesar” con un aviso claro.

> **Importante:** este worker (`run_worker`) atiende el chat y el botón "Procesar PJUD". La
> **actualización masiva por cadencia** (revisar todas las causas que tocan) la hace el comando
> `update_due_causas` (sección 2), que también abre el navegador. Puedes correr ambos a la vez.

**Correrlo (en la carpeta del proyecto, con el venv):**
```bash
python manage.py run_worker --api https://ai-assist-attorney.azurewebsites.net
```
En tu Mac córrelo en tu **sesión iniciada** (el Chrome aparece). En un servidor Linux sin pantalla:
```bash
xvfb-run -a python manage.py run_worker --api https://ai-assist-attorney.azurewebsites.net
```

**Dejarlo siempre encendido:**

- **Mac (launchd, corre en tu sesión gráfica):** crea `~/Library/LaunchAgents/cl.asistente.worker.plist`:
  ```xml
  <?xml version="1.0" encoding="UTF-8"?>
  <plist version="1.0"><dict>
    <key>Label</key><string>cl.asistente.worker</string>
    <key>ProgramArguments</key>
    <array>
      <string>/ruta/al/proyecto/.venv/bin/python</string>
      <string>manage.py</string><string>run_worker</string>
      <string>--api</string><string>https://ai-assist-attorney.azurewebsites.net</string>
    </array>
    <key>WorkingDirectory</key><string>/ruta/al/proyecto</string>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>StandardOutPath</key><string>/ruta/al/proyecto/logs/worker.log</string>
    <key>StandardErrorPath</key><string>/ruta/al/proyecto/logs/worker.err</string>
  </dict></plist>
  ```
  Cárgalo: `launchctl load ~/Library/LaunchAgents/cl.asistente.worker.plist`. (Requiere la sesión
  iniciada para el Chrome visible; si el Mac se duerme, el worker se pausa.)

- **Linux (systemd + Xvfb):** `/etc/systemd/system/asistente-worker.service`:
  ```ini
  [Unit]
  Description=asistente-legal worker
  After=network-online.target
  [Service]
  WorkingDirectory=/ruta/al/proyecto
  ExecStart=/usr/bin/xvfb-run -a /ruta/al/proyecto/.venv/bin/python manage.py run_worker --api https://ai-assist-attorney.azurewebsites.net
  Restart=always
  EnvironmentFile=/ruta/al/proyecto/.env
  [Install]
  WantedBy=multi-user.target
  ```
  `sudo systemctl enable --now asistente-worker`.

---

## 2. Tareas programadas (cron) — qué hace cada una

Corren on-premise (acceso a la BD + PJUD). Para qué sirve cada comando:

| Comando | Qué hace | Cadencia sugerida |
|---|---|---|
| `update_due_causas --ingest` | Revisa las causas que tocan según la **frecuencia de cada usuario**, scrapea **solo lo que cambió** (incremental, reusa el navegador), indexa al RAG, detecta fechas, y **cobra** la actualización a cada seguidor. Detecta trámites nuevos y deja notificaciones pendientes. Al final **envía de inmediato** los avisos **urgentes** (quien lo activó). | Diario, 06:00 |
| `send_digests` | Envía los **resúmenes** por correo respetando la configuración de cada usuario (`/notificaciones/`): **cadencia** (2x/semana por defecto, lun y jue), **hora**, modo **solo-novedades** vs **siempre-con-reporte de estado**, y **avisos urgentes** al instante. **Cobra** cada envío (tarifas `notification_digest`/`notification_urgent`). Como respeta la hora elegida por cada usuario, conviene correrlo **cada hora**. | Cada hora |
| `enviar_avisos_agenda` | Manda un correo por usuario con sus **fechas próximas** (audiencias, comparendos, remates) según la anticipación que configuró. Cobra `agenda_reminder` solo al enviar. | Diario, 07:00 |

**Crontab de ejemplo** (en el host on-prem). Ojo: `update_due_causas` **scrapea** (necesita
navegador); en un servidor Linux va con `xvfb-run`. `send_digests` y `enviar_avisos_agenda` **no**
usan navegador → corren bien desde cron en cualquier lado.
```cron
# Actualiza y cobra por cadencia + detecta novedades (06:00)
0 6 * * *   cd /ruta/al/proyecto && xvfb-run -a /ruta/al/proyecto/.venv/bin/python manage.py update_due_causas --ingest --max 0 >> logs/update.log 2>&1
# Envía los resúmenes según la cadencia/hora de cada usuario + urgentes (cada hora)
0 * * * *   cd /ruta/al/proyecto && /ruta/al/proyecto/.venv/bin/python manage.py send_digests >> logs/digests.log 2>&1
# Avisos de agenda (07:00)
0 7 * * *   cd /ruta/al/proyecto && /ruta/al/proyecto/.venv/bin/python manage.py enviar_avisos_agenda >> logs/agenda.log 2>&1
```

> **En tu Mac:** `cron` no ve la sesión gráfica (Aqua), así que el de scraping (`update_due_causas`)
> desde `crontab` puede no abrir el navegador. Para scraping programado conviene el servidor Linux
> con Xvfb, o correrlo en tu sesión. Los otros dos sí andan por `crontab` del Mac.

### Modo continuo / loop (sin cron)

`update_due_causas` puede correr **en bucle** (worker continuo) en vez de por cron, con un **delay
entre pasadas**. Dos variantes:

```bash
# (a) CONTINUO POR CADENCIA: cada 30 min revisa lo que toca y COBRA por cadencia (como el cron, pero
#     en un proceso que queda vivo). Equivale a la actualización normal, sin depender de crontab.
python manage.py update_due_causas --ingest --max 0 --loop --loop-delay 1800

# (b) DETECCIÓN RÁPIDA (deseo "loop infinito"): revisa TODAS las causas para detectar trámites antes
#     de que venza la cadencia, SIN cobrar por pasada (--no-bill) y SIN martillar PJUD (--min-refresh
#     = no re-revisar una causa vista hace < N s). Loopea con un delay corto.
python manage.py update_due_causas --ingest --max 0 --loop --loop-delay 600 \
       --force --no-bill --min-refresh 3600
```

**¿Cómo le pega a la facturación?** El cobro **no** depende de cuántas veces se scrapee: cada
seguidor paga su `causa_update` **según su cadencia** (`last_billed_at` + su frecuencia), no por
pasada. Por eso la variante (b) usa `--no-bill`: detecta más rápido (los **avisos urgentes** salen
antes y el **análisis IA** de un trámite se hace una sola vez, cacheado), pero **no cobra de más**.
El cobro por cadencia lo sigue haciendo una corrida normal —por ejemplo la variante (a) o el cron
diario—, que **no re-scrapea** lo que (b) ya dejó fresco (`last_scraped_at`), solo cobra a los due.
Patrón recomendado: **(b) corriendo siempre** para alertas tempranas **+ (a)/cron una vez al día**
para el cobro por cadencia. Sé gentil con PJUD: `--min-refresh` alto y `--loop-delay` razonable.

> **Causas sin info:** ahora quedan con **fecha de revisión** (no se re-consultan en cada pasada);
> se reintentan recién cuando vence su cadencia, y **no se cobran** (no hubo datos). Antes quedaban
> en bucle constante.

> **Configuración por usuario:** cada persona ajusta sus notificaciones en **`/notificaciones/`**
> (cadencia, hora, solo-novedades vs reporte de estado, urgentes al instante, canal). Defaults:
> activado, **2x/semana (lun y jue 08:00)**, siempre-con-reporte. Los **precios** por envío están en
> `/admin` → *Tarifas de servicio* (`notification_digest`, `notification_urgent`); ponlos en `0` para
> dejarlos gratis mientras calibras.

> **Para que SALGAN los correos** hace falta SMTP en el `.env`/app settings (`EMAIL_HOST_USER`,
> `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`); si están vacíos, los correos van a consola/log y no
> se envían.

Referencia de todos los comandos: `docs/COMANDOS.md`. Arquitectura: `docs/ARQUITECTURA.md`.
</content>
