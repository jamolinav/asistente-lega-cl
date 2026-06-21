"""Orquestación: scrapear una causa → persistir entidades → (opcional) ingestar al RAG."""
from __future__ import annotations

from datetime import datetime

from django.db import transaction
from django.utils import timezone


def _to_date(s):
    """Parsea fechas de PJUD (dd/mm/yyyy o yyyy-mm-dd). Devuelve None si no se puede."""
    s = (s or "").strip()[:10]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return None


@transaction.atomic
def _persist(causa, result):
    from apps.causas.models import (Anexo, Cuaderno, EscritoPorResolver, Exhorto, Historia,
                                    InformacionReceptor, Litigante, Notificacion, ParteCanonica)

    h = result.header or {}
    for f in ("caratulado", "est_adm", "proc", "ubicacion", "etapa", "estado_proc"):
        if h.get(f):
            setattr(causa, f, h[f][:250])

    causa.litigantes.all().delete()
    for li in result.litigantes:
        parte = None
        if li.get("rut"):
            parte, _ = ParteCanonica.objects.get_or_create(
                organization=causa.organization, rut=li["rut"],
                defaults={"nombre_normalizado": li.get("nombre_razon_social", ""), "persona": li.get("persona", "")})
        Litigante.objects.create(
            causa=causa, parte_canonica=parte, participante=li.get("participante", ""),
            rut=li.get("rut", ""), persona=li.get("persona", ""),
            nombre_razon_social=li.get("nombre_razon_social", ""))

    cuaderno_by_name = {}
    for cu in result.cuadernos:
        obj, _ = Cuaderno.objects.get_or_create(causa=causa, nombre=cu["nombre"],
                                                defaults={"pjud_value": cu.get("pjud_value", "")})
        cuaderno_by_name[cu["nombre"]] = obj
    causa.cuadernos.all().exclude(id__in=[c.id for c in cuaderno_by_name.values()]).delete()
    Historia.objects.filter(cuaderno__causa=causa).delete()
    for tr in result.historia:
        cuaderno = cuaderno_by_name.get(tr.get("cuaderno")) or next(iter(cuaderno_by_name.values()), None)
        if cuaderno is None:
            cuaderno = Cuaderno.objects.create(causa=causa, nombre="1 - Principal")
            cuaderno_by_name["1 - Principal"] = cuaderno
        Historia.objects.create(
            cuaderno=cuaderno, folio=tr.get("folio", "")[:20], tramite=tr.get("tramite", ""),
            desc_tramite=tr.get("desc_tramite", ""), fec_tramite=tr.get("fec_tramite", ""),
            etapa=tr.get("etapa", ""), foja=tr.get("foja"), docs=tr.get("docs", []))

    # ── entidades secundarias (reemplazo total en cada scrape) ──
    causa.notificaciones.all().delete()
    for n in result.notificaciones:
        Notificacion.objects.create(
            causa=causa, rol=n.get("rol", "")[:30], estado_notif=n.get("estado_notif", "")[:50],
            tipo_notif=n.get("tipo_notif", "")[:50], fecha_tramite=_to_date(n.get("fecha_tramite")),
            tipo_part=n.get("tipo_part", "")[:50], nombre=n.get("nombre", "")[:200],
            tramite=n.get("tramite", "")[:120], obs_fallida=n.get("obs_fallida", ""))

    causa.escritos_por_resolver.all().delete()
    for e in result.escritos:
        EscritoPorResolver.objects.create(
            causa=causa, tipo_escrito=e.get("tipo_escrito", "")[:120],
            solicitante=e.get("solicitante", "")[:200], fecha_ingreso=_to_date(e.get("fecha_ingreso")),
            doc=e.get("doc", "")[:2000])

    causa.exhortos.all().delete()
    for x in result.exhortos:
        Exhorto.objects.create(
            causa=causa, rol_origen=x.get("rol_origen", "")[:30], tipo_exhorto=x.get("tipo_exhorto", "")[:120],
            rol_destino=x.get("rol_destino", "")[:30], tribunal_destino=x.get("tribunal_destino", "")[:200],
            estado_exhorto=x.get("estado_exhorto", "")[:50], fecha_ordena=_to_date(x.get("fecha_ordena")),
            fecha_ingresa=_to_date(x.get("fecha_ingresa")))

    causa.anexos.all().delete()
    for a in result.anexos:
        Anexo.objects.create(
            causa=causa, doc=(a.get("doc_url", "") or "")[:2000], fecha=_to_date(a.get("fecha")),
            referencia=a.get("referencia", "")[:255])

    causa.informacion_receptores.all().delete()
    for r in result.receptor:
        InformacionReceptor.objects.create(
            causa=causa, datos_retiro=r.get("datos_retiro", ""), fecha_retiro=_to_date(r.get("fecha_retiro")),
            estado=r.get("estado", "")[:50])

    causa.save()


def _store_snippet_bytes(frs) -> int:
    """Guarda en la BD (FechaSnippetImage) el PNG de cada recorte, para servirlo desde la nube.

    Lee `snippet_path` (disco on-premise) y persiste los bytes. Best-effort: si el archivo no
    existe o no se puede leer, se omite (el chat seguirá enlazando, sin imagen).
    """
    import os

    from apps.causas.models import FechaSnippetImage

    rows = []
    for fr in frs:
        path = getattr(fr, "snippet_path", "") or ""
        if not fr.pk or not path or not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except Exception:  # noqa: BLE001
            continue
        if data:
            rows.append(FechaSnippetImage(fecha=fr, png=data))
    if rows:
        FechaSnippetImage.objects.bulk_create(rows, ignore_conflicts=True)
    return len(rows)


def _persist_fechas(causa, pdf_files, download_dir, *, progress=None) -> int:
    """Detecta fechas de audiencia en los PDF (OCR incluido) + recorta la 'foto' del dato,
    y las guarda como FechaRelevante (reemplazo total). Idempotente por (fecha, tipo).
    `progress(i, total, path)` opcional para mostrar avance."""
    import os
    from datetime import date as _date

    from apps.causas.models import FechaRelevante
    from apps.rag.insights import detect_fechas

    snip_dir = os.path.join(str(download_dir), "snippets")
    objs, seen = [], set()
    total = len(pdf_files)
    for i, pdf in enumerate(pdf_files, 1):
        if progress:
            progress(i, total, pdf["path"])
        for f in detect_fechas(pdf["path"], snip_dir):
            key = (f.get("fecha_iso"), f.get("tipo"))
            if key in seen:
                continue
            seen.add(key)
            fecha = None
            if f.get("fecha_iso"):
                try:
                    fecha = _date.fromisoformat(f["fecha_iso"])
                except Exception:
                    pass
            objs.append(FechaRelevante(
                causa=causa, tipo=(f.get("tipo") or "")[:40], fecha=fecha,
                fecha_texto=(f.get("fecha_texto") or "")[:60], contexto=f.get("contexto", ""),
                source_path=(pdf["path"] or "")[:2000], page=f.get("page", 0),
                snippet_path=(f.get("snippet_path") or "")[:2000], via_ocr=bool(f.get("ocr"))))
    causa.fechas_relevantes.all().delete()
    FechaRelevante.objects.bulk_create(objs)
    _store_snippet_bytes(objs)
    # Las fechas detectadas alimentan la agenda de cada seguidor que la tenga activa.
    try:
        from apps.causas.agenda import sync_agenda_for_causa
        sync_agenda_for_causa(causa)
    except Exception as exc:  # noqa: BLE001
        import logging
        logging.getLogger("scraping").warning("[agenda] sync %s: %s", causa.rit, exc)
    return len(objs)


def scrape_and_ingest(causa, *, download_dir, embedder=None, progress=None,
                      headless=None, max_pdfs=0, ingest=True, notify=True, force_refresh=False,
                      session=None):
    """Scrapea la causa, persiste sus entidades y (si ingest) reindexa sus PDFs.

    `notify=False` (carga inicial / baseline): persiste todo SIN generar notificaciones,
    aunque haya trámites; sirve para cargar por primera vez causas que ya se venían
    siguiendo en otro sistema, sin avisar de trámites históricos. Las actualizaciones
    posteriores (notify=True, por defecto) sí detectan y avisan solo los trámites nuevos.

    INCREMENTAL (eficiencia): una revisión de causa SIN cambios no re-descarga los PDFs
    (ya están en disco), no re-ingesta (los chunks ya existen) ni re-corre OCR. Solo se
    reprocesan los documentos NUEVOS (o no indexados aún). `force_refresh=True` fuerza
    re-descarga + reproceso completo (reproceso/baseline tras un cambio en el scraper).
    """
    from django.conf import settings as _s
    from apps.causas.models import Historia
    from apps.notifications.detection import detect_new_tramites
    from apps.notifications.service import record_changes
    from .registry import get_scraper

    if headless is None:  # por defecto, navegador VISIBLE (PJUD no carga en headless)
        headless = getattr(_s, "SCRAPER_HEADLESS", False)

    _old = list(Historia.objects.filter(cuaderno__causa=causa).values("folio", "etapa", "fec_tramite", "foja"))

    if progress:
        progress(phase="scraping_metadata", percent=20, message="Leyendo la causa en PJUD...")
    scrape_kwargs = dict(
        corte_pjud=causa.corte.pjud_value, tribunal_pjud=causa.tribunal.pjud_value,
        libro_pjud=causa.libro_tipo.pjud_value, rol=causa.rol, anio=causa.anio,
        download_dir=download_dir, force_refresh=force_refresh)
    if session is not None:
        result = session.scrape(**scrape_kwargs)  # navegador REUSADO entre causas
    else:
        from django.conf import settings as _settings
        scraper = get_scraper(causa.competencia.codigo, headless=headless, max_pdfs=max_pdfs,
                              retries=getattr(_settings, "SCRAPER_RETRIES", 3),
                              retry_delay=getattr(_settings, "SCRAPER_RETRY_DELAY", 30))
        result = scraper.scrape(**scrape_kwargs)

    if not result.found:
        # error transitorio (con .error) → 'error' reintentable (NO se marca revisión, se reintenta).
        # sin error → 'no_info' legítimo: se marca la REVISIÓN (last_scraped_at) para respetar la
        # cadencia y NO re-consultar la misma causa en cada corrida (evita martillar PJUD). No se
        # toca last_updated_at (no hubo datos) → no se cobra.
        if result.error:
            causa.status = causa.Status.ERROR
            causa.save(update_fields=["status"])
        else:
            causa.status = causa.Status.NO_INFO
            causa.last_scraped_at = timezone.now()
            causa.save(update_fields=["status", "last_scraped_at"])
        return result

    # Trámites nuevos solo si ya había datos previos (baseline). En la primera carga
    # (sin previos) o con notify=False NO se notifica nada.
    nuevos = detect_new_tramites(_old, result.historia) if _old else []
    result.nuevos = len(nuevos)
    _persist(causa, result)
    if nuevos and notify:
        record_changes(causa, nuevos)

    # ¿Cambió algo? PDFs recién bajados, trámites nuevos, o reproceso forzado.
    fresh = [f for f in result.pdf_files if f.get("meta", {}).get("downloaded", True)]
    changed = bool(nuevos) or bool(fresh) or force_refresh

    if ingest and embedder is not None and result.pdf_files:
        from apps.rag.ingest import ingest_pdf  # import perezoso (pgvector solo si se indexa)
        from apps.rag.models import RagDocument
        indexed = set(RagDocument.objects.filter(
            causa=causa, status=RagDocument.Status.INDEXED).values_list("source_path", flat=True))
        # Solo reindexar lo NUEVO (recién bajado) o lo que aún no está indexado: evita
        # re-extraer texto/OCR de PDFs sin cambios (el embedding ya estaba; ahora ni se lee).
        pending = [f for f in result.pdf_files
                   if f.get("meta", {}).get("downloaded", True) or f["path"] not in indexed]
        total = len(pending)
        for i, pdf in enumerate(pending):
            try:  # un PDF corrupto NO debe dejar la causa sin terminar (status nueva)
                ingest_pdf(causa=causa, source_path=pdf["path"], embedder=embedder,
                           pjud_meta=pdf.get("meta", {}), is_demand=bool(pdf.get("meta", {}).get("is_demand")))
            except Exception as exc:  # noqa: BLE001
                import logging
                logging.getLogger("scraping").warning("[ingest] PDF %s falló: %s", pdf.get("path"), exc)
            if progress:
                progress(phase="indexing", percent=60 + int((i + 1) / total * 35),
                         message=f"Indexando documentos... ({i + 1}/{total})")

    # Detección de fechas de audiencia (OCR + recorte). Solo si algo cambió: el OCR es
    # caro y una causa sin trámites nuevos conserva sus fechas ya detectadas.
    if getattr(_s, "DETECT_FECHAS", True) and result.pdf_files and changed:
        try:
            n = _persist_fechas(causa, result.pdf_files, download_dir)
            if n:
                import logging
                logging.getLogger("scraping").info("[fechas] %s: %d fecha(s) relevante(s) detectada(s)", causa.rit, n)
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("scraping").warning("[fechas] %s: %s", causa.rit, exc)

    causa.status = causa.Status.READY
    causa.last_scraped_at = causa.last_updated_at = timezone.now()
    causa.save(update_fields=["status", "last_scraped_at", "last_updated_at"])
    return result
