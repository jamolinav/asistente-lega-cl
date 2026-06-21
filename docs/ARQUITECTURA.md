# Arquitectura — asistente·legal (nube + on-premise)

Cómo está armado el sistema en producción: una **web en Azure App Service** (Brazil South) y
una **parte on-premise en Chile** (Postgres, worker de scraping y un agente de túnel), unidas por
un **Azure Relay Hybrid Connection**. El principio rector es que **los datos legales (causas,
PDFs, RAG) viven en Chile**; la nube solo expone la interfaz y orquesta, sin alojar el corpus.

> Documento complementario: pasos de despliegue en `DEPLOYMENT.md`; comandos operativos en
> `docs/COMANDOS.md`; capacidad y crecimiento en `docs/CAPACIDAD.md`.

## 1. Vista general

```mermaid
flowchart LR
  subgraph Nube["Azure — Brazil South"]
    AS["App Service: ai-assist-attorney<br/>Django ASGI (gunicorn+uvicorn)<br/>UI + API de jobs · WhiteNoise"]
    HC["Azure Relay — Hybrid Connection<br/>postgres-onprem<br/>(namespace relay-asistente-legal,<br/>región Chile Central)"]
  end
  subgraph OnPrem["On-premise — Chile (Mac + Docker)"]
    AZB["azbridge (agente Relay)<br/>solo salida 443"]
    PG[("Postgres + pgvector<br/>contenedor asistente_legal_db :5432")]
    WK["worker (run_worker)<br/>Playwright + Chrome real<br/>embeddings bge-m3<br/>orquesta el chat"]
  end
  LLM["LLM en la nube<br/>(Anthropic / OpenAI)"]

  AS -- "SQL psycopg<br/>host=asistente-legal-db:5432" --> HC
  HC <-. "WebSocket TLS 443 (saliente)" .-> AZB
  AZB --> PG
  WK -- "long-poll jobs + heartbeat<br/>HTTPS saliente" --> AS
  WK --> PG
  WK -. "fragmentos mínimos (saliente)" .-> LLM
```

Si tu visor no renderiza Mermaid, en palabras: el App Service abre conexiones **hacia** el Relay
y el worker abre conexiones **hacia** el App Service. **Nada entra a la red de casa**: tanto
`azbridge` como el `worker` solo hacen **salida** por HTTPS/443, por eso funciona detrás de un
router hogareño con IP dinámica y CGNAT.

## 2. Componentes

| Pieza | Dónde corre | Rol |
|---|---|---|
| **App Service** `ai-assist-attorney` | Azure, plan `ServicePlan-Brasil-01` (Premium v3 **P1v3**), **Brazil South** | Web Django (ASGI con gunicorn+uvicorn): login, Mis causas, agenda, facturación, panel de estudio/consola, y la **API de jobs** que el worker consulta. Estáticos vía WhiteNoise. |
| **Azure Relay Hybrid Connection** | Namespace `relay-asistente-legal`, RG `RG_Yo_Liquido_PJUD`, **Chile Central** | Punto de encuentro del túnel. Conexión `postgres-onprem`, endpoint **`asistente-legal-db:5432`**. |
| **azbridge** | On-prem, contenedor Docker (`asistente_azbridge`, imagen `azbridge:0.16`, `platform: linux/amd64` emulado en Apple Silicon) | Agente del Relay. "Remote forwarder": escucha la hybrid connection y reenvía a `db:5432`. Solo salida 443. |
| **Postgres + pgvector** | On-prem, contenedor `asistente_legal_db` (`pgvector/pgvector:pg16`), servicio `db`, puerto 5432 | Única base de datos: auth, causas, billing, jobs, conversaciones y el **RAG** (vectores `pgvector` + índice HNSW). |
| **worker** | On-prem (`python manage.py run_worker`) | Scraping PJUD (Playwright + **Chrome real**, navegador visible), OCR/embeddings **bge-m3 locales**, retrieval y **orquestación del chat** (llama al LLM hacia afuera enviando solo los fragmentos mínimos). |
| **LLM** | Nube (Anthropic/OpenAI) | Síntesis del chat/análisis. Solo recibe los fragmentos recuperados, no el corpus. |

## 3. Flujos

**Web → base de datos.** El App Service usa el ORM de Django (psycopg) con
`POSTGRES_HOST=asistente-legal-db`, `PORT=5432`. Esa conexión se enruta por la Hybrid Connection
→ Relay → `azbridge` → Postgres en Chile. Para la web, es como tener la BD "local" (solo que con
latencia de cruce, ver §7).

**Chat (asíncrono).** Con `CHAT_ASYNC=true`, el App Service **no responde el chat**: encola un job,
persiste el mensaje del usuario y aplica el bloqueo "una pregunta en vuelo". El **worker on-prem**
toma el job por **long-poll** (`/api/jobs/next`), recupera del RAG, llama al LLM y devuelve el
resultado (`/api/jobs/{id}/result`). Cada poll emite un **heartbeat**; si el worker deja de latir,
la web bloquea nuevas preguntas con un aviso claro. El front reanuda tras F5 vía polling de estado.

**Scraping / actualización.** Corre **on-prem** (necesita Chrome real + salida a PJUD). `update_due_causas`
revisa por cadencia, deduplica el scrape, descarga PDFs (incremental: no re-baja lo que ya está),
indexa al RAG y detecta fechas (OCR). Programado por cron (§8).

## 4. Conectividad: Relay + azbridge (la pieza clave)

El problema: la web está en la nube pero la BD está en una casa con internet hogareño (IP dinámica,
sin puertos abiertos, posible CGNAT). La solución es **Azure App Service Hybrid Connections** con
el agente **azbridge** (herramienta oficial de Microsoft, multiplataforma — corre nativa en macOS,
acá la usamos como contenedor):

- **Solo salida 443.** `azbridge` abre una conexión WebSocket **saliente** al Relay. No se abren
  puertos en el router, no se necesita IP fija ni escapar del CGNAT. Mismo patrón que el worker.
- **Mapeo de nombres.** En el portal el endpoint quedó `asistente-legal-db:5432` (con guiones,
  porque Azure no permite guion bajo). En el `docker-compose`, `azbridge` reenvía la hybrid
  connection `postgres-onprem` al servicio **`db`** (el contenedor real es `asistente_legal_db`).
  El App Service usa `POSTGRES_HOST=asistente-legal-db`; el nombre del contenedor (con guion bajo)
  solo lo usa azbridge internamente. **No hay que hacerlos coincidir.**
- **Permisos.** `azbridge` usa la política SAS **`defaultListener`** (claim *Listen*) del Relay.

Comando efectivo del agente (desde el `command:` del servicio):
`azbridge -T postgres-onprem:db:5432 -x "<connection-string defaultListener>"`.

## 5. Docker on-premise

`docker-compose.yml` levanta dos servicios en la misma red:

- **`db`** — `pgvector/pgvector:pg16`, publica `5432`, volumen `pgdata`, healthcheck con `pg_isready`.
- **`azbridge`** — imagen `${AZBRIDGE_IMAGE}`, `platform: linux/amd64` (emulado en M4),
  `restart: unless-stopped`, `depends_on db (healthy)`, `command: -T ${RELAY_NAME}:db:5432 -x ${RELAY_CXN} -v`.

Los secretos (`RELAY_NAME`, `RELAY_CXN`, `AZBRIDGE_IMAGE`) van en `.env` (gitignored). Levantar:
`docker compose up -d azbridge` y verificar `RemoteForwardBridgeOnline` en `docker compose logs azbridge`.

## 6. Variables de entorno

**App Service** (Configuration → app settings):

| Variable | Valor / nota |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.prod` |
| `DJANGO_SECRET_KEY` | secreto fuerte |
| `DJANGO_DEBUG` | `false` |
| `ALLOWED_HOSTS` | `ai-assist-attorney.azurewebsites.net` (+ dominio propio) |
| `CSRF_TRUSTED_ORIGINS` | `https://ai-assist-attorney.azurewebsites.net` |
| `APP_BASE_URL` | igual que arriba (enlaces de correos) |
| `POSTGRES_HOST` | **`asistente-legal-db`** (endpoint de la Hybrid Connection) |
| `POSTGRES_PORT/DB/USER/PASSWORD` | `5432` / `asistente_legal` / `asistente` / *(fuerte en prod)* |
| `ANTHROPIC_API_KEY` (y/o `OPENAI_API_KEY`) | claves LLM |
| `LLM_DEFAULT_PROVIDER` | `anthropic` |
| `CHAT_ASYNC` | `true` (el worker responde el chat) |
| `WORKER_API_TOKEN` | secreto compartido web↔worker |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` (Oryx instala dependencias) |
| `DISABLE_COLLECTSTATIC` | `true` (los estáticos los junta `startup.sh` en runtime) |

**On-premise** (`.env` junto al `docker-compose.yml`): `AZBRIDGE_IMAGE`, `RELAY_NAME`, `RELAY_CXN`,
y para el worker `WORKER_API_TOKEN` + claves LLM + `SCRAPER_*`.

Arranque del App Service: `startup.sh` → `migrate` + `collectstatic` + `gunicorn config.asgi:application
-k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000 --timeout 600`.

## 7. Decisiones y límites

- **Datos en Chile, sin Postgres en la nube.** Se descartó BD administrada en Azure (costo + residencia).
  La única BD es la on-prem; la nube la alcanza por el túnel. No se usa el "split" de dos bases
  (router pendiente): hoy es **una sola BD** `default`.
- **No SQLite en File Share.** Se evaluó y se descartó: el esquema necesita pgvector (SQLite no lo
  soporta) y SQLite sobre SMB tiene locking poco confiable / riesgo de corrupción.
- **Always-on.** Como Postgres + azbridge + worker viven en el Mac, **el sitio funciona mientras ese
  equipo esté encendido, despierto y con internet**. Para usuarios reales conviene un equipo dedicado
  24/7 en Chile.
- **Latencia.** App Service (Brasil) ↔ Postgres (Chile) cruza fronteras: ~40 ms por consulta. Tolerable
  para piloto; el relay en Chile Central no lo cambia (el cruce es inevitable con web-en-Brasil + BD-en-Chile).
- **Reserva = Brazil South.** La reserva de 3 años (≈1 año restante) es de esa región; mover el App
  Service a Chile Central la desperdiciaría. Se revisa al vencer.
- **Costo del túnel.** El Relay cobra por *listener* (~US$5/mes, incluye 5 GB/mes); muy por debajo de
  una BD administrada. El App Service está cubierto por la reserva.

## 8. Operación (cron)

Los jobs recurrentes corren **donde está el worker** (acceso a BD + PJUD):
`update_due_causas --ingest` (diario), `send_digests` (cada 2 h), `enviar_avisos_agenda` (diario).
En Linux con `xvfb-run` para el navegador visible; en el Mac, el scraping necesita la sesión gráfica
iniciada. Detalle en `DEPLOYMENT.md §5`.

## 9. Pendientes / a futuro

- **Worker en producción** apuntando al App Service (`run_worker --api https://…`) para activar el chat.
- **Equipo always-on** en Chile para Postgres + worker + azbridge (hoy el Mac).
- **Región Chile Central** para el App Service al vencer la reserva de Brasil (baja la latencia).
- **Split real de BD** (router) si en algún momento se quiere que la nube no toque la BD on-prem.
- **Almacenamiento de objetos** para PDFs (MinIO/Blob) cuando el disco lo amerite (ver `CAPACIDAD.md`).
</content>
