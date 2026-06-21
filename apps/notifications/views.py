# Vistas de la app "notifications": panel de preferencias del usuario.
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_time

from .models import NotificationPreference

# Envíos estimados al mes por cadencia (para mostrar el costo aproximado).
_PER_MONTH = {"off": 0, "daily": 30, "twice_week": 8, "weekly": 4}


@login_required
def preferences(request):
    from apps.billing.models import BillingSettings
    from apps.billing.services import quote
    from apps.causas.models import AgendaConfig

    pref = NotificationPreference.get_for(request.user)
    agenda, _ = AgendaConfig.objects.get_or_create(user=request.user)

    if request.method == "POST":
        if request.POST.get("action") == "agenda":
            agenda.enabled = bool(request.POST.get("agenda_enabled"))
            agenda.notificar_email = bool(request.POST.get("agenda_email"))
            dias = [int(x) for x in re.findall(r"\d+", request.POST.get("dias_aviso", ""))]
            agenda.dias_aviso = sorted({d for d in dias if 0 <= d <= 60}, reverse=True)[:6]
            agenda.save()
            messages.success(request, "Preferencias de agenda guardadas.")
        else:
            pref.enabled = bool(request.POST.get("enabled"))
            pref.cadence = request.POST.get("cadence", pref.cadence)
            t = parse_time(request.POST.get("send_time", "") or "")
            if t:
                pref.send_time = t
            wds = [w for w in request.POST.getlist("weekdays") if w.isdigit() and 0 <= int(w) <= 6]
            if wds:
                pref.weekdays = ",".join(wds)
            pref.send_mode = request.POST.get("send_mode", pref.send_mode)
            pref.activity_report = bool(request.POST.get("activity_report"))
            pref.urgent_immediate = bool(request.POST.get("urgent_immediate"))
            pref.channel_email = bool(request.POST.get("channel_email"))
            pref.save()
            messages.success(request, "Preferencias de notificaciones guardadas.")
        return redirect("notif_prefs")

    cfg = BillingSettings.get_solo()
    precio_digest = quote("notification_digest", 1)
    precio_urgent = quote("notification_urgent", 1)
    per_month = _PER_MONTH.get(pref.cadence, 0)
    ctx = {
        "pref": pref,
        "agenda": agenda,
        "weekdays_sel": pref.weekday_list(),
        "dias_txt": ", ".join(str(d) for d in agenda.dias()),
        "precio_digest": precio_digest,
        "precio_urgent": precio_urgent,
        "precio_digest_clp": round(precio_digest * cfg.fx_usd_clp),
        "precio_urgent_clp": round(precio_urgent * cfg.fx_usd_clp),
        "est_mensual": precio_digest * per_month,
        "est_mensual_clp": round(precio_digest * per_month * cfg.fx_usd_clp),
        "per_month": per_month,
        "cadence_choices": NotificationPreference.Cadence.choices,
        "mode_choices": NotificationPreference.SendMode.choices,
        "dias_semana": [(0, "Lun"), (1, "Mar"), (2, "Mié"), (3, "Jue"), (4, "Vie"), (5, "Sáb"), (6, "Dom")],
    }
    return render(request, "notifications/preferences.html", ctx)
