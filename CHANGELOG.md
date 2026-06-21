# Changelog — asistente·legal

Formato basado en [Keep a Changelog](https://keepachangelog.com/) y versionado semántico
(`MAYOR.MENOR.PARCHE`). La versión vive en el archivo `VERSION` y se muestra en el pie de la app.

## [2.12.0] — 2026-06 — "Procesar PJUD": estado vivo, reanudable y una a la vez

### Corregido
- **Reprocesaba como nueva causas ya cargadas.** El "onboarding" se detectaba por `last_scraped_at`
  (nulo en las causas migradas) → cobraba/trataba como alta inicial. Ahora se detecta por **datos
  existentes** (`Historia`): si la causa ya tiene trámites es **actualización** (incremental, solo
  valida trámites nuevos), no alta.

### Agregado
- **Estado en vivo del procesamiento.** "Procesar PJUD" ahora es asíncrono con feedback: el botón
  muestra el avance ("En cola…", "Leyendo la causa en PJUD…", "Revisando documentos…") leyendo el
  progreso que reporta el worker (`scrape_causa` → `update_progress`).
- **Reanudable tras F5/re-login.** La causa queda en estado `processing` y el front reengancha el
  polling al recargar (endpoint `causa_state`); no se pierde el estado.
- **Una sola solicitud a la vez.** El backend evita jobs duplicados por causa (si ya hay uno en
  vuelo, devuelve ese) y el front bloquea el resto de botones mientras hay uno procesando.
- Al terminar, la lista se actualiza sola (estado, "actualizada", trámites nuevos).

## [2.11.1] — 2026-06 — Robustez: scrape async no deja la causa "colgada"

### Corregido
- Si el worker falla al scrapear un job `scrape_causa` (p.ej. falta Playwright en el worker), la causa
  ya no queda atascada en estado `processing`: se marca `error` para poder reintentar desde la web.

> **Operación:** el worker on-premise necesita `pip install -r requirements/worker.txt` (incluye
> **Playwright**, que NO está en el `base.txt` del App Service) + `python -m playwright install chromium`.
> El App Service debe tener `SCRAPE_ASYNC=true` para **encolar** (nunca scrapea en la nube).

## [2.11.0] — 2026-06 — Procesar PJUD en la nube + cadencia robusta + modo continuo

### Corregido
- **Causas "sin info en PJUD" ya no quedan en bucle.** Antes no se les asignaba fecha de revisión y
  se re-consultaban en cada corrida. Ahora `no_info` marca `last_scraped_at` (revisión) y la cadencia
  decide re-scrapear por **`last_scraped_at`** (cuándo se revisó), no por `last_updated_at`. No se
  cobran (no hubo datos) y se reintentan recién al vencer su cadencia. Los errores transitorios (PJUD
  caído) sí se reintentan en la próxima corrida.

### Agregado
- **"Procesar PJUD" funciona en la nube.** Con `SCRAPE_ASYNC=true` el botón **encola** un job
  `scrape_causa` que el **worker on-premise** ejecuta (abre el navegador real, scrapea, indexa, cobra
  el procesamiento manual y dispara avisos urgentes). Gatea por heartbeat y evita duplicados. En dev
  (`SCRAPE_ASYNC=false`) sigue inline. El cobro manual se movió a `apps/causas/billing.py` (reutilizable
  por la vista y el worker).
- **Modo continuo / loop del scraping** en `update_due_causas`: `--loop`, `--loop-delay` y
  `--min-refresh` (anti-martilleo). Permite un worker continuo por cadencia, o una variante de
  **detección rápida** (`--loop --force --no-bill --min-refresh`) que detecta trámites antes del
  vencimiento de la cadencia sin cobrar de más (el cobro sigue por cadencia). Documentado en
  `docs/WORKER-Y-CRON.md` con el impacto en facturación.

## [2.10.2] — 2026-06 — Home accesible para usuarios logueados

### Cambiado
- El **home (marketing) ahora es accesible para todos**: ya no redirige a los usuarios logueados al
  dashboard. Tras iniciar sesión se cae igual en el dashboard (`LOGIN_REDIRECT_URL=dashboard`).
- Nav: enlaces **"Inicio"** (home) y **"Panel"** (dashboard) para usuarios logueados, en escritorio y
  móvil, para no perder ningún acceso.

## [2.10.1] — 2026-06 — Acceso al chat desde todos los dashboards

### Cambiado
- Banner protagonista de **Chat** también en los dashboards de **administrador** y **superadmin**
  (antes solo en el de usuario). Importante en móvil, donde el nav queda tras el menú: el chat queda
  a un toque desde el panel.

## [2.10.0] — 2026-06 — Home público de marketing + sugerencias contextuales

### Agregado
- **Home público nuevo** (`templates/home.html`): landing potente con hero animado (demo de chat real
  que muestra progreso → respuesta con cita → sugerencias), secciones de features con micro-animaciones
  (chat IA, carga masiva multi-formato, alertas con análisis IA y recomendación por rol, conversaciones
  por causa, agenda automática + avisos), "cómo funciona" en 3 pasos, bloque de seguridad/privacidad y
  CTA final. Respeta `prefers-reduced-motion` y el tema claro/oscuro.
- **Sugerencias contextuales en el chat**: tras cada respuesta aparecen 1-3 preguntas de seguimiento
  generadas según el contexto (LLM rápido en el worker, `suggest_followups`), como chips que se envían
  al click. Las preguntas configurables (`SuggestedQuestion`) siguen como punto de partida inicial.

### Cambiado
- **Botón de Chat con protagonismo** en el nav (estilo botón primario, escritorio y móvil).
- **Dashboard de usuario** repasado: CTA de chat destacado, tarjeta de Agenda con próximas fechas,
  Notificaciones enlazada al panel (ya no "Próximamente") y saldo visible en la tarjeta de Crédito.

## [2.9.1] — 2026-06 — Recortes (imágenes) visibles también en la nube

### Corregido
- Las **imágenes de los recortes** (la "foto" del dato: fechas/audiencias) no se veían en el chat
  del **App Service** porque `snippet_path` apunta al **disco on-premise** (donde el worker generó
  el PNG) y la nube no tiene ese archivo (404 → ❓).

### Agregado
- Modelo `causas.FechaSnippetImage` (1:1 con `FechaRelevante`): guarda el PNG **en la BD del VPS**
  (compartida) para servirlo desde cualquier lado. El worker lo persiste al detectar fechas
  (`_store_snippet_bytes` en la ingesta). La vista `fecha_snippet` ahora sirve **primero desde la BD**
  y, si no, desde el archivo local (modo inline on-prem). Migración `causas.0007`.
- Comando `backfill_snippets` (correr **on-premise**) para cargar a la BD los recortes ya existentes.

## [2.9.0] — 2026-06 — Panel de notificaciones (cadencia, urgentes, reporte de estado)

### Agregado
- **Panel de notificaciones por usuario** en `/notificaciones/` (enlace en el nav). Permite configurar:
  interruptor maestro, **cadencia** (2x/semana por defecto — lun y jue —, diaria, semanal o sin
  resúmenes), **días** y **hora** de envío, modo **solo si hay novedades** vs **enviar siempre con
  reporte de estado**, **reporte de actividad** (causas seguidas y revisadas por día), **avisos
  urgentes al instante** y **canal** (correo; WhatsApp próximamente). Incluye además los avisos de
  **agenda** (activación, días de anticipación).
- **Reporte de estado / actividad**: aunque no haya novedades, el usuario puede recibir un correo que
  confirma que el monitoreo está activo (total de causas seguidas y cuántas se revisaron por día,
  ej. "35 causas revisadas en los últimos 2 días").
- **Avisos urgentes inmediatos**: al detectar algo urgente, `update_due_causas` lo envía de inmediato
  (a quien lo activó); el resto espera al resumen programado.
- **Cobro por notificación** (configurable): tarifas `notification_digest` y `notification_urgent`
  (precios iniciales US$0.02 y US$0.03 por correo, editables en `/admin` → *Tarifas de servicio*;
  ponlas en 0 para dejarlas gratis). El panel muestra el costo estimado según la cadencia.

### Cambiado
- `send_digests` ahora respeta la **cadencia/hora/modo de cada usuario** (antes: un intervalo global
  anti-spam) y además **descarga los urgentes**. Conviene programarlo **cada hora** (antes cada 2 h).
- Modelo `notifications.NotificationPreference` (1 por usuario) + migración `0004`; tarifas sembradas
  en `billing.0002`.

## [2.8.0] — 2026-06 — UX del chat: progreso, fecha/hora y preguntas sugeridas

### Agregado
- **Feedback de progreso en lenguaje no técnico.** Mientras el worker on-premise procesa una
  pregunta, el indicador del chat va mostrando en qué está ("Analizando tu consulta…", "Buscando
  en los documentos de la causa…", "Revisando los antecedentes…", "Afinando la respuesta…") en
  lugar de solo "En cola…". El worker reporta el avance vía `update_progress` y el front lo refleja
  en el polling de estado (ya existente).
- **Fecha y hora en cada mensaje** del chat (hora si es de hoy; día + hora si es anterior).
- **Panel de preguntas sugeridas** (FAQ clicable) que orienta al usuario sobre qué puede preguntar.
  Configurable desde el admin (modelo `chat.SuggestedQuestion`: texto, alcance causa/general/ambas,
  orden, activación). Se siembran 7 por defecto y se ocultan una vez que la conversación arranca.

### Técnico
- `answer_question(..., progress=callback)`: callback opcional para reportar fases; el handler
  `chat_answer` lo arma a partir del `_job_id` (inyectado por `process_job`).
- Migraciones `chat.0002` (modelo) y `chat.0003` (seed de preguntas por defecto, idempotente).

## [2.7.1] — 2026-06 — Preparación para despliegue en Azure App Service

### Agregado
- **WhiteNoise** para servir estáticos en App Service (middleware + `CompressedStaticFilesStorage`
  en producción).
- `requirements.txt` en la raíz (lo que instala Oryx) que referencia `requirements/base.txt`.
- `startup.sh`: migra, junta estáticos y arranca ASGI (gunicorn + uvicorn worker, timeout largo
  para el long-poll del chat).
- `CSRF_TRUSTED_ORIGINS` configurable (default `https://*.azurewebsites.net`).

### Infra
- Conectividad nube↔on-premise vía **Azure Relay Hybrid Connection** + agente **azbridge** (servicio
  en `docker-compose.yml`): el App Service alcanza el Postgres on-premise solo con salida HTTPS, sin
  exponer la red ni IP fija.

## [2.7.0] — 2026-06 — Sesión estilo Selenium (una ventana, "Limpiar" entre causas)

### Cambiado
- El modo sesión ahora reusa **una sola ventana** (como en Selenium): carga el portal y abre el
  panel de búsqueda una vez, y entre causa y causa **cierra el modal de detalle y pulsa "Limpiar"**
  para resetear los combos — **sin recargar el portal**. Recargar la SPA de PJUD con la sesión ya
  iniciada era lo que dejaba la 2ª búsqueda sin cargar el formulario (timeout + reciclaje).
- Se separan los pasos del scraper para reusarlos en ambos flujos: `_abrir_consulta` (abre el
  panel), `_buscar(abrir=…)`, `_leer_causa` (lectura común) y `_resetear_form` (cerrar modal +
  `Limpiar`, `#btnConLimpiar`). El flujo de navegador-por-causa (`--no-session`, worker) no cambia.

### Nota
- Si "Limpiar" fallara, la sesión recarga el portal y reabre el panel para no quedar trabada.
  Validado en sandbox: reuso de la 2ª causa en la misma ventana, reset entre causas, recycle/error.

## [2.6.4] — 2026-06 — Fix: contexto limpio por causa (la 2ª búsqueda dejaba de cargar)

### Corregido
- En modo sesión, a partir de la 2ª causa el primer clic en el portal se iba a timeout (30s) y
  solo andaba tras reciclar (la "espera larga"). Causa: se **reusaba el contexto** (cookies/
  almacenamiento) entre causas y el portal de PJUD quedaba en un estado donde la 2ª búsqueda no
  cargaba el formulario. Ahora cada causa usa un **contexto nuevo** (sesión fresca, como el flujo
  antiguo), reusando solo el **proceso de Chrome** (lo caro). Sigue evitándose el arranque en frío.

## [2.6.3] — 2026-06 — Fix: Playwright en hilo aparte (la sesión sobrevive a la 2ª causa)

### Corregido
- En modo sesión, la 2ª causa (y hasta un navegador recién relanzado) se colgaba al clickear el
  portal. Causa raíz: Playwright (sync) y el ORM de Django compartían el **mismo hilo**; al correr
  el ORM entre causa y causa, el loop asyncio de Playwright quedaba en mal estado y la siguiente
  causa se trababa. (El modo viejo no lo sufría porque cerraba el navegador antes de tocar la BD.)
- Ahora **toda la operación de Playwright vive en un hilo dedicado** dentro de `CivilSession`; el
  hilo principal solo recibe los `ScrapeResult` y hace el ORM. La sesión sobrevive causa tras
  causa, cada una con su página limpia. Validado en sandbox (incl. el caso de la 2ª causa).

## [2.6.2] — 2026-06 — Fix: página nueva por causa en la sesión

### Corregido
- En modo sesión, a partir de la 2ª causa el clic en el portal se colgaba
  (`Locator.click: Timeout 30000ms`): se reusaba la **misma página**, que conservaba el modal/
  formulario de la causa anterior y dejaba botones no accionables. Ahora la sesión abre una
  **página nueva y limpia por causa** reusando browser+contexto (la sesión/cookies). Lo caro es
  relanzar Chrome, no crear una pestaña → se mantiene la ganancia de velocidad y desaparece el
  cuelgue. La pestaña se cierra al terminar cada causa.

## [2.6.1] — 2026-06 — Fix: ORM de Django dentro de la sesión de navegador

### Corregido
- `update_due_causas` en modo sesión fallaba en cada causa con `SynchronousOnlyOperation`
  ("You cannot call this from an async context"): al mantener el navegador abierto, Playwright
  (sync) deja vivo un loop asyncio en el hilo y el ORM de Django corre "dentro" de ese contexto.
  Se desactiva el guardia async-unsafe **solo** en el proceso del comando/worker y **solo** al usar
  sesión (es seguro: un único hilo, llamadas secuenciales). El modo `--no-session` y el flujo del
  worker (navegador propio por causa, que cierra antes del ORM) no se ven afectados.

## [2.6.0] — 2026-06 — Sesión de navegador reutilizable (scraping más rápido)

### Agregado
- **Modo sesión** en `update_due_causas`: reusa un mismo navegador (Chrome real) para varias
  causas en vez de lanzar y cerrar uno por causa — elimina el **arranque en frío por causa**, que
  era el grueso de la pausa entre causas. El navegador se **recicla cada N causas**
  (`SCRAPER_SESSION_BATCH`, default 10) y **ante error** (un browser en mal estado se sana solo al
  relanzarlo, y refresca cookies/sesión), con **reintento** de esa causa en un navegador nuevo.
- **`--shard i/N`**: reparte las causas entre procesos para correr en paralelo desde terminales
  aparte (ej. `--shard 0/2` en una y `--shard 1/2` en otra). Reparto disjunto y determinista.
- Flags `--session-batch N` (override del lote por navegador) y `--no-session` (un navegador por
  causa, para depurar). Setting `SCRAPER_SESSION_BATCH`.

### Nota
- Mantén la concurrencia baja (2-3 shards): cada Chrome real pesa y PJUD no se debe martillar.
- El reuso de navegador en vivo (cerrar modal / volver al formulario limpio por causa) se valida
  contra PJUD; la lógica de sesión/reciclaje/shard está validada en sandbox (13 checks).

## [2.5.1] — 2026-06 — Logs de progreso en la actualización

### Agregado
- `update_due_causas` ahora **muestra el avance** en la terminal: total de causas a revisar y,
  por cada una, `[i/total] RIT — carátula` con su desenlace (`✓ N trámite(s) nuevo(s)` o
  `✓ sin cambios`, `✗ error`) y el **tiempo** que tardó. Antes no imprimía nada y no se sabía si
  avanzaba ni cuánto faltaba.
- `ScrapeResult.nuevos` (nº de trámites nuevos detectados) para reportar el desenlace.

### Nota
- La **pausa entre causas** se debe a que se lanza un **Chrome real nuevo por causa** (arranque en
  frío + apertura del portal) y se cierra al terminar — necesario para la anti-detección de PJUD.
  Acortarla requiere un modo "sesión" que mantenga un solo navegador abierto entre causas
  (pendiente; ver el chat).

## [2.5.0] — 2026-06 — Actualización incremental (eficiencia de scraping)

### Mejorado
- Revisar una causa ya cargada ahora es **incremental**. Si no hay cambios, el sistema **no
  re-descarga** sus PDF (ya están en disco), **no re-indexa** (los chunks ya existen) ni vuelve
  a correr OCR. Solo se procesan los documentos **nuevos**. Antes, cada revisión re-bajaba los
  ~95 PDF de la causa y re-corría OCR sobre todos: pesado para PJUD y lento.
- El nombre de cada PDF es estable y direccionado por contenido (md5 del token del documento),
  así que un archivo ya en disco corresponde al mismo documento inmutable → se omite la descarga
  (validando que el archivo exista y empiece con la firma `%PDF`).
- `baseline_causas --force` ahora además **re-descarga** todo (reproceso limpio, p. ej. tras un
  cambio en el scraper).

### Impacto
- Una revisión sin novedades pasa de ~minutos (bajar todos los PDF + OCR) a ~segundos (navegar +
  comparar trámites). Hace cómodo revisar miles de causas de forma secuencial o en pocas tandas
  paralelas, sin golpear a PJUD.

## [2.4.0] — 2026-06 — Recomendación dirigida por rol

### Agregado
- Cuando se reconoce la **posición procesal** del usuario (demandante/demandado) y un trámite
  relevante lo amerita, el correo incluye una **recomendación dirigida** ("Recomendación para ti
  como Demandado: …"), generada por una capa de IA **por usuario** sobre el análisis compartido.
- Solo en trámites `highlight`/`urgent`, con `Análisis IA` activado, y solo si se identificó al
  usuario como parte. Se incluye también en la previsualización (`previsualizar_correo`).

## [2.3.0] — 2026-06 — Revisión bajo demanda

### Agregado
- `update_due_causas` acepta `--user <email>` (acota a un usuario) y `--force` (ignora la
  cadencia y revisa todas sus causas ahora): permite chequear novedades y disparar correos bajo
  demanda, sin esperar a que la frecuencia las marque como "due".

## [2.2.1] — 2026-06 — Documentación de comandos + limpieza

### Agregado
- `docs/COMANDOS.md`: referencia completa de todos los comandos (procesar causas, fechas,
  agenda, notificaciones, auditoría, mantención) con parámetros, ejemplos y una receta para
  revisar un usuario de punta a punta. Enlazado desde el README.
- Comando `limpiar_reportes`: borra los archivos de reporte/revisión generados (CSV/HTML);
  dry-run por defecto, `--si` para borrar, `--runs N` para podar registros de revisión antiguos.
- `.gitignore`: ignora los reportes generados (`reportes/`, `auditoria*.csv`, etc.).

## [2.2.0] — 2026-06 — Identificación automática del litigante

### Agregado
- El usuario puede ingresar su **RUT** (opcional) en su perfil; con eso el sistema identifica
  automáticamente si es **parte** (demandante/demandado) en cada causa, cruzándolo con los
  litigantes. Si no da RUT, usa su **nombre completo** como respaldo.
- La **IA del chat** adapta sus respuestas y recomendaciones a la posición procesal del usuario.
- Badge "Eres: …" en Mis causas cuando se reconoce al usuario como parte.

## [2.1.0] — 2026-06 — Correo de novedades enriquecido

### Mejorado
- Digest por correo rediseñado, inspirado en el de v1 pero más completo:
  - Saludo personalizado + descripción.
  - **Listado rápido** de causas con novedades (para escanear de un vistazo).
  - Detalle por causa con análisis IA (resumen, plazos, puntos clave) + **últimos trámites**
    (no solo los nuevos).
  - Doble botón por causa: **Ver detalle** y **Consultar con IA** (abre el chat de esa causa).
  - **Estado general** de las causas (total, al día, sin info, última revisión) + actividad reciente.
  - Pie de página informativo.
- Comando `comparar_correo` ahora cubre en v2 las **mismas causas** que el digest de v1.

## [2.0.0] — 2026-06 — Reescritura (v2)

Reescritura completa desde cero de `ai-assist-attorney` (v1). Abogado AI sobre causas civiles
del Poder Judicial de Chile: scrapea PJUD, indexa documentos (RAG), responde citando fuentes,
detecta cambios y avisa.

### Arquitectura
- Django 5.2 (ASGI), PostgreSQL + pgvector, Python 3.12; worker on-premise (los datos no salen de Chile).
- Capa LLM multi-proveedor (Anthropic/OpenAI) por *tiers*; embeddings locales (bge-m3).
- Servidor MCP que expone las herramientas; chat con orquestador + tools.

### Causas y datos
- **Causa global compartida**: un registro por RIT, seguido por varios usuarios; el procesamiento
  se deduplica y cada seguidor paga según su propia cadencia.
- Scraper PJUD completo (Chrome real anti-detección): multi-cuaderno, pestañas (notificaciones,
  escritos, exhortos), modales (anexos, receptor), descarga de **todos** los PDF por trámite.
- Importación masiva con IA + mapeo estricto al catálogo oficial (no ingresa lo que no calza).
- OCR de PDF escaneados + detección de fechas de audiencia con recorte de la imagen del dato.

### Funcionalidades
- Chat RAG con citas; análisis cross-causa.
- **Agenda** por usuario: fechas futuras detectadas, con aviso anticipado por correo (opt-in).
- **Notificaciones**: detección de trámites nuevos + digest por correo HTML con análisis IA.
- Análisis IA de trámite (opcional), con cobro por usuario.
- Facturación por créditos: tarifas configurables, gráfico de gastos/abonos, panel de
  **rentabilidad** (ingresos vs costo real de IA) para el superadmin.
- Panel de estudio jurídico (equipos, compartición, facturación, config IA).
- UI: filtros y acciones masivas en causas, sistema de botones unificado, responsive.

### Auditoría v1 → v2
- Comando `auditar_vs_v1` (compara causas y trámites contra la base de v1).
- Comando `comparar_correo` (correo de v1 vs digest de v2, lado a lado).

---

> Notas de versiones anteriores: v1 (`ai-assist-attorney`) fue el sistema original sobre el que
> se validó esta reescritura. Esta es la primera versión etiquetada de la nueva app.
