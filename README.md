# asistente-legal-cl

Asistente legal con IA para causas del Poder Judicial de Chile. Un agente actúa como abogado experto sobre **tus** causas: extrae la información del portal (scraping), la indexa para búsqueda semántica (RAG) y responde con contexto, citando la fuente. Detecta cambios y notifica automáticamente. Compatible con **ChatGPT y Claude** vía una capa de abstracción y un servidor **MCP**.

> Reescritura greenfield de la v1 (`ai-assist-attorney`). Diseño completo en `../ai-assist-attorney/rediseno_v2/02_documento_diseno.md`.

## Arquitectura (resumen)

Dos sitios, comunicación **solo saliente** desde on-premise:

- **Azure App Service (nube):** UI, auth, billing, cola de Jobs (long polling), servidor MCP. Alcanza el **Postgres on-premise por un túnel** (Azure Relay Hybrid Connection + agente `azbridge`), solo con salida desde la red de casa.
- **On-premise (Chile):** worker que hace scraping (Playwright), ingesta, **embeddings locales**, retrieval y orquestación del chat (llama al LLM en la nube hacia afuera). **PostgreSQL + pgvector** (única BD).

Los datos legales y los embeddings **viven en Chile**; a la nube solo viajan los fragmentos mínimos
recuperados (al LLM) y los resultados de las consultas (al App Service por el túnel cifrado).

> Arquitectura completa (Azure, Relay, azbridge, Docker, flujos, costos): **[`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md)**.

## Roles

- **superadmin** — plataforma: catálogo de modelos/precios, proveedores, créditos, salud del worker, todas las organizaciones.
- **admin** — estudio jurídico: usuarios, equipos, compartición de causas, billing y defaults LLM de su organización.
- **user** — abogado o persona natural: chat, sus causas, notificaciones y crédito.

## Estructura

```
config/                 # proyecto Django (settings split, asgi/wsgi, urls)
  settings/ base.py · dev.py · prod.py
apps/
  accounts/             # User (login por email), Organization, Team, roles  [M1]
  billing/              # wallet, tarifas, pagos, medición                    [M2+]
  catalog/              # data de referencia POR competencia (corte/tribunal) [M2]
  causas/               # Causa + entidades PJUD + ParteCanonica              [M2]
  rag/                  # documents/chunks/embeddings (pgvector) + retrieval  [M3]
  llm/                  # abstracción de proveedor (OpenAI/Anthropic) + router[M4]
  mcp/                  # servidor MCP (tools, transporte)                    [M7]
  chat/                 # conversaciones, mensajes, progreso reanudable       [M4/M10]
  jobs/                 # cola + API long-poll + protocolo del worker         [M6]
  scraping/             # Playwright, adaptadores por competencia (worker)    [M5]
  notifications/        # motor de actualización, digests, reglas             [M8]
worker/                 # entrypoint on-premise (loop long-poll, outbox)
requirements/           # base.txt (web) · worker.txt · dev.txt
docker-compose.yml      # Postgres + pgvector para desarrollo
```

## Puesta en marcha (desarrollo)

Requisitos: Python 3.12, Docker.

```bash
# 1. Base de datos (Postgres + pgvector)
docker compose up -d db

# 2. Entorno e dependencias
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements/dev.txt

# 3. Variables de entorno
cp .env.example .env        # edita SECRET_KEY y claves de API

# 4. Migraciones y superusuario (superadmin de plataforma)
python manage.py migrate
python manage.py createsuperuser     # login por email

# 5. Servidor (ASGI)
python manage.py runserver
# o: uvicorn config.asgi:application --reload
```

## Comandos

Todos los comandos de administración (procesar causas, detectar fechas, agenda, notificaciones,
auditoría v1↔v2, mantención, etc.) con sus parámetros y ejemplos están en
**[`docs/COMANDOS.md`](docs/COMANDOS.md)**. El despliegue y el cron están en `DEPLOYMENT.md`.

## Estado

Scaffold inicial (**M0**). Próximos hitos: **M1** auth + roles + login · **M2** modelo de datos + migración desde la v1. Ver el roadmap (§16) del documento de diseño.
