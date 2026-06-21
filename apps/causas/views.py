import os

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Causa


def _org(user):
    from apps.accounts.services import get_or_create_primary_org
    return get_or_create_primary_org(user)


@login_required
def mis_causas(request):
    # Causa global compartida: el usuario ve las causas que SIGUE (no las de su org).
    from collections import Counter
    from django.db.models import Q
    from apps.catalog.models import Tribunal
    from apps.notifications.models import CausaUserSettings
    from apps.billing.services import quote

    base = Causa.objects.filter(usuarios=request.user).select_related("tribunal").prefetch_related("litigantes")
    total_causas = base.count()

    # Filtros (GET): texto (carátula/RIT), estado, tribunal.
    q = (request.GET.get("q") or "").strip()
    estado = (request.GET.get("estado") or "").strip()
    tribunal_id = (request.GET.get("tribunal") or "").strip()
    qs = base
    if q:
        qs = qs.filter(Q(caratulado__icontains=q) | Q(rit__icontains=q))
    if estado:
        qs = qs.filter(status=estado)
    if tribunal_id.isdigit():
        qs = qs.filter(tribunal_id=tribunal_id)
    causas = list(qs.order_by("-id"))

    settings_map = {s.causa_id: s for s in
                    CausaUserSettings.objects.filter(user=request.user, causa__in=causas)}
    # Rol del usuario en cada causa (si dio RUT o nombre), para mostrarlo y personalizar la IA.
    detectar_rol = bool(getattr(request.user, "rut", "") or request.user.full_name)
    identificar_rol = None
    if detectar_rol:
        from apps.causas.litigantes import identificar_rol
    for c in causas:
        s = settings_map.get(c.id)
        c.user_freq = s.update_frequency if s else CausaUserSettings.Frequency.WEEKLY
        c.ai_on = bool(s and s.ai_analysis_enabled)
        info = identificar_rol(request.user, c) if detectar_rol else None
        c.user_rol = info["rol"] if info else ""

    # Resumen por estado y opciones de los desplegables: sobre TODAS las seguidas.
    cnt = Counter(base.values_list("status", flat=True))
    status_summary = [{"label": label, "count": cnt[val], "value": val}
                      for val, label in Causa.Status.choices if cnt.get(val)]
    tribunales = list(Tribunal.objects.filter(causa__usuarios=request.user)
                      .distinct().order_by("nombre").values("id", "nombre"))
    return render(request, "causas/list.html", {
        "causas": causas,
        "total_causas": total_causas,
        "shown": len(causas),
        "filtered": bool(q or estado or tribunal_id),
        "status_summary": status_summary,
        "freq_choices": CausaUserSettings.Frequency.choices,
        "status_choices": Causa.Status.choices,
        "tribunales": tribunales,
        "f_q": q, "f_estado": estado, "f_tribunal": tribunal_id,
        "update_cost": quote("causa_update", 1),
        "ai_cost": quote("tramite_ai_analysis", 1),
    })


def _causas_back(request):
    """Vuelve a la lista conservando los filtros (next relativo) si viene."""
    nxt = request.POST.get("next") or ""
    return nxt if nxt.startswith("/") else "causas_list"


@login_required
@require_POST
def causas_bulk(request):
    """Acciones masivas sobre las causas SELECCIONADAS por el usuario: fijar frecuencia,
    activar/desactivar Análisis IA, o dejar de seguir. Solo afecta a sus propias causas."""
    from apps.notifications.models import CausaUserSettings
    from .follow import follow_causa, leave_causa

    ids = request.POST.getlist("ids")
    action = request.POST.get("action", "")
    causas = list(Causa.objects.filter(pk__in=ids, usuarios=request.user))
    if not causas:
        messages.info(request, "No seleccionaste ninguna causa.")
        return redirect(_causas_back(request))
    n = len(causas)
    if action == "frecuencia":
        freq = (request.POST.get("update_frequency") or "").strip()
        valid = dict(CausaUserSettings.Frequency.choices)
        if freq not in valid:
            messages.error(request, "Frecuencia inválida.")
        else:
            for c in causas:
                follow_causa(request.user, c, frequency=freq)
            messages.success(request, f"Frecuencia «{valid[freq]}» aplicada a {n} causa(s).")
    elif action in ("ia_on", "ia_off"):
        on = action == "ia_on"
        for c in causas:
            s = follow_causa(request.user, c)
            s.ai_analysis_enabled = on
            s.save(update_fields=["ai_analysis_enabled"])
        messages.success(request, f"Análisis IA {'activado' if on else 'desactivado'} en {n} causa(s).")
    elif action == "unfollow":
        for c in causas:
            leave_causa(request.user, c)
        messages.success(request, f"Dejaste de seguir {n} causa(s): se quitaron de tu agenda y se "
                                  "detuvieron sus cobros. Tus conversaciones se conservan y las causas "
                                  "se mantienen para otros usuarios.")
    else:
        messages.error(request, "Acción no reconocida.")
    return redirect(_causas_back(request))


@login_required
def set_causa_frequency(request, pk):
    causa = get_object_or_404(Causa, pk=pk, usuarios=request.user)
    from apps.notifications.models import CausaUserSettings
    freq = (request.POST.get("update_frequency") or "").strip()
    valid = dict(CausaUserSettings.Frequency.choices)
    if freq in valid:
        from .follow import follow_causa
        follow_causa(request.user, causa, frequency=freq)
        messages.success(request, f"Frecuencia de actualización de {causa.rit}: {valid[freq]}.")
    else:
        messages.error(request, "Frecuencia inválida.")
    return redirect("causas_list")


# Tipos canónicos para sembrar el selector aunque aún no se haya detectado ninguno.
_TIPOS_BASE = ["audiencia", "comparendo", "vista de la causa", "remate", "lanzamiento"]


def _tipos_agenda(user):
    """Tipos de evento disponibles: los detectados/usados por el usuario + base canónica."""
    from .models import EventoAgenda, FechaRelevante
    vistos = set(FechaRelevante.objects.filter(causa__usuarios=user).values_list("tipo", flat=True))
    vistos |= set(EventoAgenda.objects.filter(user=user).values_list("tipo", flat=True))
    return sorted({t.strip() for t in (vistos | set(_TIPOS_BASE)) if t and t.strip()})


@login_required
def agenda(request):
    """Agenda del usuario: configuración (opt-in) + próximos eventos con su 'foto' + alta manual."""
    from datetime import date as _date
    from apps.billing.services import quote
    from .models import AgendaConfig, EventoAgenda

    cfg, _ = AgendaConfig.objects.get_or_create(user=request.user)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "config":
            cfg.enabled = request.POST.get("enabled") in ("1", "on", "true")
            cfg.notificar_email = request.POST.get("notificar_email") in ("1", "on", "true")
            dias = sorted({int(x) for x in __import__("re").findall(r"\d+", request.POST.get("dias_aviso", ""))
                           if 0 <= int(x) <= 60}, reverse=True)
            cfg.dias_aviso = dias or AgendaConfig.DIAS_AVISO_DEFAULT
            # Modelo de EXCLUSIÓN: guardamos los tipos que el usuario NO quiere (los que
            # mostró el formulario y dejó sin marcar). Todo lo demás —incluidos tipos nuevos
            # que aparezcan después— se incluye por defecto. Preservamos exclusiones de tipos
            # que no se mostraron esta vez.
            known = {t.strip() for t in request.POST.getlist("tipos_all") if t.strip()}
            quiero = {t.strip() for t in request.POST.getlist("tipos") if t.strip()}
            prev_ocultos = [t for t in (cfg.tipos_excluidos or []) if t not in known]
            cfg.tipos_excluidos = sorted(set(prev_ocultos) | (known - quiero))
            cfg.save()
            if cfg.enabled:
                from .agenda import sync_agenda_for_user
                n = sync_agenda_for_user(request.user)  # rellena desde fechas ya detectadas
                messages.success(request, "Agenda actualizada."
                                 + (f" Se agregaron {n} fecha(s) ya detectada(s) en tus causas." if n else ""))
            else:
                messages.success(request, "Agenda guardada (desactivada: no recibirás avisos).")
            return redirect("agenda")
        if action == "add":
            causa = Causa.objects.filter(pk=request.POST.get("causa_id") or 0, usuarios=request.user).first()
            fecha = _parse_date_iso(request.POST.get("fecha"))
            tipo = (request.POST.get("tipo") or "").strip()[:40]
            if not causa or not fecha or not tipo:
                messages.error(request, "Para agregar un evento indica causa, fecha y tipo.")
            else:
                EventoAgenda.objects.update_or_create(
                    user=request.user, causa=causa, fecha=fecha, tipo=tipo,
                    origen=EventoAgenda.Origen.MANUAL,
                    defaults={"titulo": (request.POST.get("titulo") or "")[:200],
                              "descripcion": request.POST.get("descripcion", ""), "activo": True})
                messages.success(request, f"Evento agregado a tu agenda para {causa.display_title}.")
            return redirect("agenda")

    hoy = _date.today()
    eventos = list(EventoAgenda.objects.filter(user=request.user, activo=True, fecha__gte=hoy)
                   .select_related("causa", "causa__tribunal", "fecha_relevante").order_by("fecha", "id"))
    for ev in eventos:
        ev.dias_restantes = (ev.fecha - hoy).days
    causas = list(Causa.objects.filter(usuarios=request.user).order_by("caratulado", "rit"))
    return render(request, "causas/agenda.html", {
        "cfg": cfg,
        "eventos": eventos,
        "causas": causas,
        "tipos": _tipos_agenda(request.user),
        "dias_aviso_str": ", ".join(str(d) for d in (cfg.dias_aviso or AgendaConfig.DIAS_AVISO_DEFAULT)),
        "reminder_cost": quote("agenda_reminder", 1),
    })


@login_required
@require_POST
def agenda_evento_borrar(request, pk):
    """Quita un evento de la agenda del usuario. Soft-delete: así un evento automático
    no reaparece en la próxima sincronización."""
    from .models import EventoAgenda
    ev = get_object_or_404(EventoAgenda, pk=pk, user=request.user)
    ev.activo = False
    ev.save(update_fields=["activo"])
    messages.success(request, "Evento quitado de tu agenda.")
    return redirect("agenda")


def _parse_date_iso(s):
    from datetime import datetime
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime((s or "").strip()[:10], fmt).date()
        except Exception:
            pass
    return None


@login_required
def fecha_snippet(request, pk):
    """Sirve la imagen recortada (la 'foto' del dato) de una FechaRelevante. Solo seguidores.

    Primero desde la BD (FechaSnippetImage, disponible en la nube); si no, desde el disco
    on-premise (modo inline del worker). Así la imagen se ve también en el App Service.
    """
    from django.http import FileResponse, Http404, HttpResponse
    from .models import FechaRelevante
    fr = get_object_or_404(FechaRelevante, pk=pk, causa__usuarios=request.user)
    img = getattr(fr, "snippet_image", None)
    if img is not None and img.png:
        return HttpResponse(bytes(img.png), content_type="image/png")
    if fr.snippet_path and os.path.exists(fr.snippet_path):
        return FileResponse(open(fr.snippet_path, "rb"), content_type="image/png")
    raise Http404("Recorte no disponible")


@login_required
@require_POST
def unfollow_causa(request, pk):
    """El usuario deja de seguir la causa (se desvincula). NUNCA borra la entidad:
    la causa y sus datos se mantienen para los demás seguidores."""
    causa = get_object_or_404(Causa, pk=pk, usuarios=request.user)
    from .follow import leave_causa
    leave_causa(request.user, causa)
    messages.success(request, f"Dejaste de seguir {causa.display_title}. Se quitó de tu agenda y se "
                              "detuvieron sus cobros; tus conversaciones se conservan. La causa se "
                              "mantiene para otros usuarios y puedes volver a agregarla cuando quieras.")
    return redirect("causas_list")


@login_required
def toggle_causa_ai(request, pk):
    causa = get_object_or_404(Causa, pk=pk, usuarios=request.user)
    enabled = (request.POST.get("ai_analysis_enabled") or "") in ("1", "on", "true", "True")
    from .follow import follow_causa
    s = follow_causa(request.user, causa)  # asegura que exista su preferencia
    s.ai_analysis_enabled = enabled
    s.save(update_fields=["ai_analysis_enabled"])
    messages.success(request, f"Análisis IA de trámites {'activado' if enabled else 'desactivado'} "
                              f"para {causa.display_title}.")
    return redirect("causas_list")


@login_required
def import_causas(request):
    if request.method == "POST":
        original = (request.POST.get("texto") or "").strip()
        max_chars = int(getattr(settings, "CAUSA_IMPORT_MAX_CHARS", 12000))
        texto = original[:max_chars]
        truncated = len(original) > max_chars
        candidates = []
        if texto:
            from .bulk import extract_causa_candidates
            try:
                candidates = extract_causa_candidates(texto)
            except Exception:  # noqa: BLE001  (timeout, error del proveedor, formato no reconocido…)
                messages.error(request, "No se pudo analizar el texto (puede ser demasiado largo o con un "
                                        "formato que no reconozco). Pega menos causas a la vez o en un "
                                        "formato más limpio (una causa por línea con RIT y carátula).")
                return render(request, "causas/import.html", {"texto": original})
        if truncated:
            messages.warning(request, "El texto era muy largo; analicé solo la primera parte. "
                                      "Pega menos causas por vez para no perder ninguna.")
        if not candidates:
            messages.info(request, "No detecté causas en el texto. Revisa que incluya el RIT (ej. C-13703-2025) "
                                   "y la carátula.")
            return render(request, "causas/import.html", {"texto": original})
        return render(request, "causas/import_review.html", {"candidates": candidates, "n": len(candidates)})
    return render(request, "causas/import.html")


@login_required
def import_confirm(request):
    from .bulk import UnmappableCausa, create_causa_from_candidate
    org = _org(request.user)
    count = int(request.POST.get("count") or 0)
    created, no_map = 0, []
    for i in range(count):
        if not request.POST.get(f"keep_{i}"):
            continue
        c = {k: request.POST.get(f"{k}_{i}", "") for k in ("rol", "anio", "tipo", "tribunal", "corte", "caratulado")}
        try:
            create_causa_from_candidate(org, request.user, c)
            created += 1
        except UnmappableCausa as e:
            no_map.append(str(e))
        except Exception:
            pass
    if created:
        messages.success(request, f"Se crearon {created} causa(s). Procésalas para traer su información desde PJUD.")
    if no_map:
        messages.warning(request, f"{len(no_map)} causa(s) NO se ingresaron porque su tribunal no coincide con el "
                                  "catálogo oficial de PJUD (corrige el tribunal e impórtalas de nuevo): "
                                  + " · ".join(no_map[:8]) + ("…" if len(no_map) > 8 else ""))
    if not created and not no_map:
        messages.info(request, "No se creó ninguna causa.")
    return redirect("causas_list")


@login_required
def procesar_causa(request, pk):
    causa = get_object_or_404(Causa, pk=pk, usuarios=request.user)
    from django.utils import timezone

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    # Guard de frescura: no re-scrapear si otro seguidor ya la actualizó hace poco
    # (deduplicación del procesamiento físico). Se puede forzar con ?force=1.
    min_refresh = int(getattr(settings, "CAUSA_MIN_REFRESH_SECONDS", 21600))
    force = request.GET.get("force") or request.POST.get("force")
    if (not force and causa.status == Causa.Status.READY and causa.last_updated_at
            and (timezone.now() - causa.last_updated_at).total_seconds() < min_refresh):
        from django.utils.timesince import timesince
        msg = (f"La causa {causa.rit} ya está actualizada (procesada hace "
               f"{timesince(causa.last_updated_at)}). No se volvió a consultar PJUD.")
        if is_ajax:
            return JsonResponse({"skipped": True, "message": msg})
        messages.info(request, msg)
        return redirect("causas_list")

    # 'Onboarding' (alta inicial) SOLO si la causa aún no tiene datos. Las causas ya cargadas
    # (incluidas las migradas, sin last_scraped_at en v2) se tratan como ACTUALIZACIÓN: solo se
    # validan trámites nuevos (incremental), no se reprocesan como nuevas.
    from apps.causas.models import Historia
    has_data = Historia.objects.filter(cuaderno__causa=causa).exists()
    service = "causa_update" if has_data else "causa_onboarding"

    # En la nube (App Service) no hay navegador ni salida a PJUD → se encola para el worker on-premise.
    if getattr(settings, "SCRAPE_ASYNC", False):
        return _procesar_async(request, causa, service=service, force=bool(force), is_ajax=is_ajax)

    from apps.llm.embeddings import LocalEmbeddingProvider
    from apps.scraping.service import scrape_and_ingest

    from .billing import bill_manual_update
    download_dir = os.path.join(str(settings.PDF_STORAGE_ROOT), str(causa.id))
    try:
        result = scrape_and_ingest(causa, download_dir=download_dir,
                                   embedder=LocalEmbeddingProvider())  # headless según setting (visible)
        if result.found:
            bill_manual_update(request.user, causa, service=service)
            msg = (f"Causa {causa.rit} procesada: {len(result.historia)} trámites, "
                   f"{len(result.pdf_files)} PDFs indexados.")
            if is_ajax:
                return JsonResponse({"done": True, "message": msg})
            messages.success(request, msg)
        else:
            msg = result.error or "No se encontró la causa en PJUD (revisa corte/tribunal/tipo/rol/año)."
            if is_ajax:
                return JsonResponse({"done": True, "warning": msg})
            messages.warning(request, msg)
    except Exception as exc:  # noqa: BLE001
        msg = f"Error procesando: {exc}"
        if is_ajax:
            return JsonResponse({"error": msg})
        messages.error(request, msg)
    return redirect("causas_list")


def _procesar_async(request, causa, *, service, force, is_ajax=False):
    """Encola el procesamiento de la causa para el worker on-premise (job `scrape_causa`).

    Gatea por heartbeat (no encola si el worker está caído) y evita duplicados (un job en
    vuelo por causa). El worker scrapea, cobra el manual y dispara avisos urgentes. En AJAX
    devuelve JSON {job_id} para que el front haga polling del progreso (y lo reanude tras F5).
    """
    from apps.jobs.models import Job, WorkerHeartbeat
    from apps.jobs.services import enqueue, update_progress

    if not WorkerHeartbeat.is_alive(getattr(settings, "WORKER_HEARTBEAT_MAX_AGE", 120)):
        msg = ("El servicio de procesamiento on-premise no está disponible en este momento. "
               "Inténtalo nuevamente en unos minutos.")
        if is_ajax:
            return JsonResponse({"error": msg, "down": True})
        messages.error(request, msg)
        return redirect("causas_list")

    existing = (Job.objects.filter(type="scrape_causa", payload__causa_id=causa.id,
                                   status__in=[Job.Status.PENDING, Job.Status.RUNNING]).order_by("-id").first())
    if existing:  # ya hay uno en vuelo → no duplicar; el front engancha el polling al job existente
        if is_ajax:
            return JsonResponse({"job_id": existing.id, "status": existing.status})
        messages.info(request, f"La causa {causa.rit} ya se está procesando. Espera el resultado.")
        return redirect("causas_list")

    job = enqueue("scrape_causa",
                  {"causa_id": causa.id, "user_id": request.user.id, "bill_service": service, "force": force},
                  organization=causa.organization)
    update_progress(job.id, phase="queued", percent=5, message="En cola…")
    Causa.objects.filter(id=causa.id).update(status=Causa.Status.PROCESSING)
    if is_ajax:
        return JsonResponse({"job_id": job.id, "status": "queued"})
    messages.info(request, f"Procesando la causa {causa.rit} en segundo plano (on-premise). "
                           "En unos minutos verás el resultado; actualiza la página.")
    return redirect("causas_list")


@login_required
def causa_state(request, pk):
    """Estado del procesamiento en vuelo de una causa (para polling / reanudación tras F5)."""
    causa = get_object_or_404(Causa, pk=pk, usuarios=request.user)
    from apps.jobs.models import Job
    job = (Job.objects.filter(type="scrape_causa", payload__causa_id=causa.id)
           .order_by("-id").first())
    if job is None:
        return JsonResponse({"status": "idle", "causa_status": causa.status})
    data = {"job_id": job.id, "status": job.status, "phase": job.phase,
            "percent": job.percent, "message": job.message, "causa_status": causa.status}
    if job.status == Job.Status.DONE:
        r = job.result or {}
        data["found"] = r.get("found")
        data["nuevos"] = r.get("nuevos", 0)
    elif job.status == Job.Status.ERROR:
        data["error"] = job.error or "Ocurrió un error procesando la causa."
    return JsonResponse(data)


@login_required
def agregar_causa(request):
    if request.method == "POST":
        from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal
        from apps.causas.models import Causa
        org = _org(request.user)
        try:
            rol = int(request.POST.get("rol") or 0)
            anio = int(request.POST.get("anio") or 0)
        except ValueError:
            rol = anio = 0
        comp = Competencia.objects.filter(id=request.POST.get("competencia_id") or 0).first()
        corte = Corte.objects.filter(id=request.POST.get("corte_id") or 0, competencia=comp).first() if comp else None
        trib = Tribunal.objects.filter(id=request.POST.get("tribunal_id") or 0, corte=corte).first() if corte else None
        libro = LibroTipo.objects.filter(id=request.POST.get("libro_id") or 0, competencia=comp).first() if comp else None
        if not all([comp, corte, trib, libro]) or not rol or not anio:
            messages.error(request, "Selecciona competencia, corte, tribunal y tipo, y completa rol/año.")
            return render(request, "causas/add.html", _add_ctx())
        # Causa GLOBAL: si ya existe (la cre\u00f3 otro usuario), no se duplica \u2192 la sigues.
        causa, created = Causa.objects.get_or_create(
            competencia=comp, corte=corte, tribunal=trib, libro_tipo=libro,
            rol=rol, anio=anio,
            defaults={"status": "new", "organization": org, "created_by": request.user})
        from .follow import follow_causa
        follow_causa(request.user, causa)
        if created:
            messages.success(request, f"Causa {causa.rit} agregada. Pulsa \u201cProcesar PJUD\u201d para traer su informaci\u00f3n.")
        elif causa.status == Causa.Status.READY:
            messages.success(request, f"La causa {causa.rit} ya estaba cargada en el sistema; ahora la sigues "
                                      "y puedes consultarla de inmediato (sin volver a procesar PJUD).")
        else:
            messages.info(request, f"Ahora sigues la causa {causa.rit} (estado: {causa.get_status_display()}).")
        return redirect("causas_list")
    return render(request, "causas/add.html", _add_ctx())


def _add_ctx():
    """Catálogo jerárquico para los combobox en cascada (en orden de carga = orden PJUD)."""
    from apps.catalog.models import Competencia, Corte, LibroTipo, Tribunal
    competencias = list(Competencia.objects.filter(activa=True).order_by("id").values("id", "nombre"))
    cortes, tribunales, libros = {}, {}, {}
    for c in Corte.objects.order_by("id").values("id", "nombre", "competencia_id"):
        cortes.setdefault(c["competencia_id"], []).append({"id": c["id"], "nombre": c["nombre"]})
    for t in Tribunal.objects.order_by("id").values("id", "nombre", "corte_id"):
        tribunales.setdefault(t["corte_id"], []).append({"id": t["id"], "nombre": t["nombre"]})
    for lb in LibroTipo.objects.order_by("id").values("id", "nombre", "competencia_id"):
        libros.setdefault(lb["competencia_id"], []).append({"id": lb["id"], "nombre": lb["nombre"]})
    return {"catalog": {"competencias": competencias, "cortes": cortes,
                        "tribunales": tribunales, "libros": libros}}
