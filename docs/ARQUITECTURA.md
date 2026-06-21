# Arquitectura — asistente·legal (App Service + VPS + worker on-premise)

Cómo quedó el sistema tras el primer despliegue (jun 2026): una **web en Azure App Service**
(Brazil South), la **base de datos en un VPS** con IP pública (PostgreSQL 16 + pgvector), y un
**worker on-premise** en Chile (scraping + embeddings + orquestación del chat). Las tres piezas se
conectan **directo, sin túnel**: la web y el worker hablan con el Postgres del VPS por SQL/SSL, y el
worker además consulta a la web por long-poll.

> **Nota histórica.** Se intentó tener el Postgres on-premise (Mac) expuesto a la nube con **Azure
> Relay Hybrid Connection + azbridge**. Se **descartó**: azbridge no es compatible con el data-path
> del App Service Hybrid Connection (TCP y auth OK, pero el protocolo Postgres se corta), y el HCM
> oficial no corre nativo en Mac. El modelo actual —Postgres en un VPS con IP directa— es más simple
> y robusto. Documentos relacionados: `DEPLOYMENT.md`, `docs/COMANDOS.md`, `docs/CAPACIDAD.md`.

## 1. Vista general

```mermaid
flowchart LR
  subgraph Nube["Azure App Service — Brazil South"]
    AS["ai-assist-attorney<br/>Django ASGI (gunicorn+uvicorn)<br/>UI + API de jobs · WhiteNoise"]
  end
  subgraph VPS["VPS AlmaLinux — 51.79.73.93"]
    PG[("PostgreSQL 16 + pgvector<br/>base asistente_legal :5432 (SSL)")]
  end
  subgraph OnPrem["On-premise — Chile (Mac)"]
    WK["worker (run_worker)<br/>Playwright + Chrome real<br/>embeddings bge-m3<br/>orquesta el chat"]
    PDFS[/"PDFs en disco<br/>PDF_STORAGE_ROOT"/]
  end
  LLM["LLM en la nube<br/>(Anthropic / OpenAI)"]

  AS -- "SQL psycopg (SSL)<br/>host=51.79.73.93:5432" --> PG
  WK -- "SQL (SSL)" --> PG
  WK -- "long-poll de jobs + heartbeat<br/>HTTPS saliente" --> AS
  WK --> PDFS
  WK -. "fragmentos mínimos" .-> LLM
```

En palabras: el App Service y el worker abren conexiones **salientes** (al VPS, y el worker también a
la web). **Nada entra a la red de casa**; el worker solo hace salida por HTTPS/5432.

## 2. Componentes

| Pieza | Dónde | Rol |
|---|---|---|
| **App Service** `ai-assist-attorney` | Azure, plan `ServicePlan-Brasil-01` (Premium v3 **P1v3**), **Brazil South**, RG `RG_Yo_Liquido_PJUD` | Web Django (ASGI, gunicorn+uvicorn): login, causas, agenda, facturación, panel + la **API de jobs** que consulta el worker. Estáticos por WhiteNoise. Conecta **directo** al Postgres del VPS (SSL). |
| **PostgreSQL 16 + pgvector** | **VPS** AlmaLinux, `51.79.73.93:5432` | **Única BD de producción** (`asistente_legal`): auth, causas, billing, jobs, conversaciones y el **RAG** (vectores pgvector + índice HNSW). `ssl=on`. Usuario de la app: `asistente`. |
| **worker** | On-premise (Chile, Mac) | `run_worker`: scraping PJUD (Playwright + **Chrome real**, visible), OCR/**embeddings bge-m3 locales**, retrieval y **orquestación del chat** (llama al LLM hacia afuera con los fragmentos mínimos). Conecta al Postgres del VPS + long-poll a la web. |
| **PDFs** | On-premise (disco del worker) | Documentos originales (`PDF_STORAGE_ROOT`). No están en la BD. |
| **LLM** | Nube (Anthropic/OpenAI) | Síntesis del chat/análisis; recibe solo los fragmentos recuperados. |

## 3. Flujos

**Web → base de datos.** El App Service usa el ORM (psycopg) con `POSTGRES_HOST=51.79.73.93` y
`sslmode=require` → SQL **directo** al VPS, cifrado.

**Chat (asíncrono, `CHAT_ASYNC=true`).** El App Service **no responde el chat**: encola un job; el
**worker on-premise** lo toma por **long-poll** (`/api/jobs/next`), hace RAG (retrieval del pgvector
del VPS + embeddings locales + LLM) y devuelve el resultado. Cada poll emite un **heartbeat**; si el
worker no está conectado, la web muestra *"El servicio de análisis no está disponible (on-premise sin
conexión)"*. **Por eso el chat requiere el worker corriendo.**

**Scraping / actualización.** Corre **on-premise** (necesita Chrome real + salida a PJUD). El worker
**escribe en el Postgres del VPS** (la misma BD que lee la web). Programado por cron.

## 4. Conectividad (directa, sin túnel)

- **App Service → VPS:** psycopg con `sslmode=require` (cifrado) y `gssencmode=disable`.
- **Worker → VPS:** igual (SQL/SSL) — usa `POSTGRES_HOST=51.79.73.93`.
- **Worker → App Service:** long-poll de jobs + heartbeat, HTTPS saliente.
- **VPS Postgres:** `ssl=on` (cert autofirmado), `listen_addresses='*'`, regla `hostssl` en
  `pg_hba.conf`. Acceso por IP con **password fuerte**.

## 5. Variables de entorno

**App Service** (Configuration → app settings):

| Variable | Valor |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_SECRET_KEY` / `DJANGO_DEBUG` | secreto / `false` |
| `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` / `APP_BASE_URL` | dominio `*.azurewebsites.net` |
| `POSTGRES_HOST` | **`51.79.73.93`** |
| `POSTGRES_PORT/DB/USER/PASSWORD` | `5432` / `asistente_legal` / `asistente` / *(fuerte)* |
| `PGSSLMODE` / `POSTGRES_SSLMODE` | `require` |
| `PGGSSENCMODE` / `POSTGRES_GSSENCMODE` | `disable` |
| `ANTHROPIC_API_KEY` (y/o `OPENAI_API_KEY`) · `LLM_DEFAULT_PROVIDER` | claves LLM · `anthropic` |
| `CHAT_ASYNC` / `WORKER_API_TOKEN` | `true` / secreto compartido con el worker |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` / `DISABLE_COLLECTSTATIC` | `true` / `true` |

Arranque: `startup.sh` → `migrate` + `collectstatic` + `gunicorn config.asgi:application -k
uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000 --timeout 600`.

**On-premise** (worker, `.env`): `POSTGRES_HOST=51.79.73.93` (+ `PORT/DB/USER/PASSWORD`, `sslmode`),
`WORKER_API_TOKEN`, claves LLM, `SCRAPER_*`, `PDF_STORAGE_ROOT`.

## 6. Decisiones y límites

- **Sin túnel.** Descartado Relay / azbridge / Hybrid Connection (ver nota histórica).
- **Residencia de datos.** La BD vive en el **VPS** (`51.79.73.93`, rango **OVH** — verificar país;
  probablemente **Canadá**). Los **PDFs originales quedan en Chile** (disco del worker), pero el
  texto extraído + vectores + metadatos están en el VPS. Si "datos en Chile" es requisito duro,
  mover la BD a un VPS chileno (mismo procedimiento).
- **Latencia.** App Service (Brasil) ↔ VPS por cada query (decenas de ms). `CONN_MAX_AGE` reusa
  conexiones para amortiguarlo.
- **El chat depende del worker on-premise** (`CHAT_ASYNC=true`). Sin worker conectado → "on-premise
  sin conexión".
- **Seguridad.** Postgres expuesto a internet → **password fuerte + SSL obligatorio** (`hostssl`).
  Idealmente restringir `pg_hba` a las IPs de salida del App Service y del worker.

## 7. Operación

- `migrate`/`collectstatic` en `startup.sh` (la BD ya tiene el esquema; `migrate` solo aplica
  migraciones **nuevas**).
- **Cron** (on-premise, donde está el worker): `update_due_causas`, `send_digests`,
  `enviar_avisos_agenda`. Ver `DEPLOYMENT.md §5`.
- **Worker:** `run_worker --api https://ai-assist-attorney.azurewebsites.net` con
  `POSTGRES_HOST=51.79.73.93`. Navegador visible (PJUD) → en servidor sin pantalla, `xvfb-run`.

## 8. Estado y pendientes

- ✅ **Web v2 desplegada** (login, causas, etc.), **data migrada** (111 causas + RAG), BD en el VPS,
  conexión directa con SSL.
- **Pendiente:** levantar el **worker on-premise** apuntando al VPS (activa el **chat** y el
  **scraping**); **cron**; **borrar** la Hybrid Connection + namespace Relay de Azure; limpiar app
  settings heredados del v1 (`SQL_*`, `SQLITE_*`, `POGSSLMODE_x`); (opcional) **SMTP** para correos.
</content>
