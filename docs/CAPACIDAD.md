# Capacidad, recursos y crecimiento — asistente·legal

Análisis para planificar el crecimiento de **~109 causas (2 usuarios)** a **10.000 causas**.
Las cifras de almacenamiento son **medidas**; las de base de datos son **estimaciones** (mídelas
con las consultas del final, porque la BD vive en tu Postgres/Docker).

## 1. Estado actual (medido)

| Recurso | Valor | Por causa |
|---|---|---|
| `storage/` total | **1,8 GB** | ~15,4 MB |
| PDFs | 10.540 archivos · **1,71 GB** | ~95 PDFs · 166 KB c/u |
| Recortes OCR (PNG) | 869 · 11 MB | despreciable |
| **Base de datos (total)** | **~577 MB** | ~5,2 MB |
| — RAG `rag_ragchunk` (vectores) | **562 MB · 39.579 chunks** | 426 chunks · ~14,5 KB c/u |
| — todo lo demás (trámites, litigantes, etc.) | ~15 MB | despreciable |
| Causas / trámites | 111 / 10.173 | — |

El **PDF es el 95% del peso en disco** y los **vectores (pgvector) son ~97% de la base de datos**.
Lo relacional (trámites, litigantes, notificaciones) es prácticamente despreciable. Las causas
grandes pesan 50–71 MB cada una en PDFs.

## 2. Proyección a 1.000 y 10.000 causas

Asumiendo un perfil similar (~15 MB y ~95 PDFs por causa; varía según el tamaño de la causa):

| Recurso | 111 (hoy, medido) | 1.000 | 10.000 | Crece |
|---|---|---|---|---|
| **PDFs (disco)** | 1,7 GB | ~15 GB | **~150 GB** (150–250 GB con varianza) | lineal con nº de causas |
| **PDFs (archivos)** | 10,5 mil | ~95 mil | **~950 mil** | lineal |
| **pgvector (RAG)** | **0,56 GB** | ~5 GB | **~50 GB** | lineal con nº de chunks |
| **Chunks RAG** | 39.579 | ~360 mil | **~3,6 millones** | 426 por causa |
| **Tablas relacionales** (trámites, etc.) | ~15 MB | ~140 MB | **~1,4 GB** | lineal, barato |

Medido: **426 chunks/causa × ~14,5 KB/chunk** (vector 1024×4 B = 4 KB en la tabla + índice HNSW
~8 KB con su copia del vector + texto/tsvector ~2,5 KB). La estimación previa (0,4–0,8 GB) calzó:
real **0,56 GB**.

**Resumen:** a 10.000 causas hablamos de **~150 GB de PDFs + ~50 GB de vectores** ≈ **~200 GB** de
datos persistentes (lo relacional, ~1,4 GB, es marginal), más la carga **operativa** de procesarlas
(lo más limitante, ver §4).

## 2.1. Hasta dónde aguanta el Mac actual

Equipo medido: **MacBook Air M4, 32 GB RAM, 780 GB de disco libre**, con Docker Desktop en **8,3 GB**.
Con ~20 MB por causa, el límite que manda es la **RAM para pgvector** (no el disco): el índice
vectorial rinde rápido mientras quepa en la caché de Postgres.

| Tramo | Qué hacer | Causas (cómodas) |
|---|---|---|
| **Hoy** | nada, así como está | hasta **~1.500** |
| Subir Docker a 20–24 GB (Settings → Resources → Memory) | un slider, gratis | **~4.000** |
| + `halfvec` (cuantización, −28% de vectores) | cambio de software | **~6.000–7.000** |
| Más allá | Postgres en caja dedicada con más RAM (o pgvector administrado); el worker sigue en el Mac | **7.000+** |

- **El disco no muerde:** 10.000 causas ≈ 206 GB de los 780 libres; recién apretaría cerca de
  ~25–30K causas.
- **El scraping** es límite operativo (ventanas/paralelismo), no del Mac. Con el re-chequeo
  incremental (v2.5.0), una revisión sin cambios es de segundos.
- **Disparador para actuar:** cuando `rag_ragchunk` pase ~la mitad de la RAM que le diste a Docker.
  Hoy 0,56 GB vs 8,3 GB → muchísima pista. Se mide con
  `SELECT pg_size_pretty(pg_total_relation_size('rag_ragchunk'));`.

Con dos palancas gratis (slider de Docker + `halfvec`), este Mac llega creíblemente a
**~6.000–7.000 causas**. Estás en ~111 → sobra pista por años al ritmo actual.

## 3. Recursos y cómo escalan

- **Almacenamiento de PDFs (disco):** el que más crece (lineal). 150 GB+ no cabe cómodo en el disco
  de un servidor pequeño ni conviene respaldarlo en el mismo lugar.
- **pgvector (embeddings):** crece con el nº de **chunks**, no de causas directamente. El índice HNSW
  vive en RAM para ser rápido: ~40–70 GB de vectores **necesitan RAM proporcional** (o degrada).
- **Cómputo de embeddings (bge-m3 local):** re-embeber 950 mil chunks es **horas/días de CPU**.
  En CPU, bge-m3 hace ~decenas de chunks/seg; con GPU, mucho más.
- **Scraping (Playwright + Chrome real):** **el cuello de botella operativo**. Cada causa toma
  ~1–3 min (navegar + descargar ~95 PDFs, sin estresar PJUD). 10.000 causas en cadencia semanal =
  **~1.400 causas/día**; 1 worker hace ~20–40/hora → se necesitan **varios workers** o ventanas largas.
- **LLM (chat + análisis IA + recomendación dirigida):** escala con el **uso**, no con el nº de causas.
  Costo controlado por tarifas y el panel de rentabilidad. El análisis de trámite ya se **cachea y
  comparte** entre seguidores (no se multiplica por usuario).
- **Correos (digests + agenda):** escala con usuarios × causas con novedades. Barato (SES ~$0,0001).

## 4. Cuellos de botella y límites (en orden de urgencia)

1. **Throughput de scraping** — a miles de causas, procesarlas a tiempo es el límite real. PJUD no
   se puede martillar; hay que paralelizar con cuidado (varios workers, cadencia, ventanas).
2. **Disco de PDFs** — 150 GB+ en disco local del worker es frágil (respaldo, fallas, costo).
3. **RAM para el índice pgvector** — HNSW rinde si el índice cabe en memoria; 40–70 GB de vectores
   exige un servidor con bastante RAM o degradación de latencia.
4. **Re-embeber** — cambiar de modelo de embeddings obliga a recalcular todo: a 10K causas es carísimo.
5. **Reproceso masivo** — un `baseline --force` sobre 10K causas es una operación de días.

## 5. Recomendaciones de diseño (elasticidad + mantención)

### Ahora (barato, alto impacto)
- **PDFs → almacenamiento de objetos** (S3 / Azure Blob / **MinIO** on-premise) en vez del disco
  local; la BD guarda solo la **referencia**. Desacopla el crecimiento del disco del servidor y
  permite respaldo/lifecycle. *Es el cambio más importante para crecer.*
- **Retención / archivado:** causas **concluidas** (estado "Terminada/Archivada") → mover sus PDFs a
  almacenamiento frío y **podar sus chunks** del RAG (o marcarlos inactivos). No todo merece estar
  "caliente" para siempre.
- **No indexar ruido al RAG:** los **"Certificados de envío"** (ya marcados `doc_n>=1`) son boilerplate;
  excluirlos del RAG baja chunks/almacenamiento sin perder valor.
- **`limpiar_reportes`** (ya existe) para los artefactos de revisión.

### Pronto (al pasar de ~1.000 causas)
- **Versionar los embeddings** (`modelo`+`dim` por chunk) para **no** re-embeber todo al cambiar de
  modelo; re-embeber solo lo que se consulta o de forma incremental.
- **pgvector: cuantización** (`halfvec`/int8). Con tus números (14,5 KB/chunk, de los cuales ~8 KB
  es el índice HNSW con su copia del vector), pasar a `halfvec` (2 bytes) baja el vector de 4→2 KB
  en tabla **e** índice → **~−28%** (≈ 50 GB → ~36 GB a 10.000 causas), con pérdida de recall mínima.
  Ajustar `m`/`ef_search` del HNSW según recall vs. memoria. `VACUUM`/reindex periódicos.
- **Worker pool + cola:** escalar el worker horizontalmente (ya hay cola de Jobs + long polling).
  Cadencia por usuario ya deduplica el scrape; repartir las corridas en el día.
- **Monitoreo:** crecimiento de `storage/`, tamaño de la BD, nº de chunks, tasa de éxito de scraping,
  y gasto LLM (panel de rentabilidad). Alertas de disco/RAM.

### A escala (10.000+)
- **Particionar** `historia` y `rag_ragchunk` (por causa/org o por fecha) y revisar índices.
- **Postgres dedicado** con RAM suficiente para el índice + réplicas de lectura si el chat lo exige.
- **GPU para embeddings** en el worker, o un servicio de embeddings dedicado.
- **Pool de conexiones** (PgBouncer) si crecen los workers/usuarios concurrentes.
- **Respaldo y DR:** PDFs en object storage con versionado; dumps de Postgres; plan de restauración.

## 6. Consultas para medir tu base de datos (Postgres real)

Corre esto en tu Postgres (psql o el panel del Docker) para reemplazar las estimaciones por datos:

```sql
-- Tamaño total de la base
SELECT pg_size_pretty(pg_database_size(current_database())) AS total;

-- Tablas más grandes (revela dónde está el peso, incl. pgvector)
SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) AS size
FROM pg_catalog.pg_statio_user_tables
ORDER BY pg_total_relation_size(relid) DESC LIMIT 12;

-- RAG: nº de chunks y peso (tabla + índice HNSW)
SELECT count(*) AS chunks, pg_size_pretty(pg_total_relation_size('rag_ragchunk')) AS size
FROM rag_ragchunk;

-- Promedio de chunks por causa (para extrapolar)
SELECT round(count(*)::numeric / NULLIF(count(DISTINCT causa_id),0), 0) AS chunks_por_causa
FROM rag_ragchunk;

-- Trámites y causas
SELECT (SELECT count(*) FROM causas_historia) AS tramites,
       (SELECT count(*) FROM causas_causa)    AS causas;
```

> Con `chunks_por_causa` real, multiplica por 10.000 y por ~10 KB para el tamaño de pgvector a escala.
> Si los números salen muy distintos a §2, ajustamos el plan.
