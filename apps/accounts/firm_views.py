"""Panel de estudio jurídico (rol admin/owner de una Organization)."""
from __future__ import annotations

from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from . import firm
from .models import Membership


def manager_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        org = firm.manager_org(request.user)
        if org is None:
            messages.error(request, "No administras ningún estudio.")
            return redirect("dashboard")
        request.firm_org = org
        return view(request, *args, **kwargs)
    return wrapper


@manager_required
def estudio_equipo(request):
    org = request.firm_org
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "invite":
            try:
                _m, created, temp_pw = firm.invite_member(
                    org, request.POST.get("email", ""),
                    role=request.POST.get("role") or Membership.Role.MEMBER, inviter=request.user)
                if created and temp_pw and settings.DEBUG:
                    messages.info(request, f"Usuario creado. Clave temporal (modo dev): {temp_pw}")
                messages.success(request, "Miembro agregado al estudio.")
            except Exception as exc:  # noqa: BLE001
                messages.error(request, f"No se pudo invitar: {exc}")
        elif action == "role":
            try:
                firm.set_member_role(org, request.POST.get("user_id"), request.POST.get("role"))
                messages.success(request, "Rol actualizado.")
            except Exception as exc:  # noqa: BLE001
                messages.error(request, str(exc))
        elif action == "remove":
            try:
                if firm.remove_member(org, request.POST.get("user_id")):
                    messages.success(request, "Miembro quitado del estudio.")
            except Exception as exc:  # noqa: BLE001
                messages.error(request, str(exc))
        return redirect("estudio_equipo")
    return render(request, "estudio/equipo.html", {
        "org": org, "members": firm.org_members(org), "roles": Membership.Role.choices})


@manager_required
def estudio_causas(request):
    from apps.causas.models import Causa
    from apps.causas.follow import follow_causa
    from apps.notifications.models import CausaUserSettings
    org = request.firm_org
    member_users = list(firm.org_member_users(org))
    if request.method == "POST":
        action = request.POST.get("action")
        causa = Causa.objects.filter(pk=request.POST.get("causa_id")).first()
        member_ids = {u.id for u in member_users}
        if causa and action == "share":
            uids = [int(x) for x in request.POST.getlist("user_ids") if x.isdigit()]
            n = 0
            for uid in uids:
                if uid in member_ids:
                    follow_causa(next(u for u in member_users if u.id == uid), causa)
                    n += 1
            messages.success(request, f"Causa compartida con {n} miembro(s).")
        elif causa and action == "unshare":
            uid = request.POST.get("user_id")
            if uid and int(uid) in member_ids:
                causa.usuarios.remove(uid)
                CausaUserSettings.objects.filter(user_id=uid, causa=causa).delete()
                messages.success(request, "Acceso quitado a ese miembro (la causa no se elimina).")
        return redirect("estudio_causas")

    causas = list(Causa.objects.filter(usuarios__in=member_users).select_related("tribunal").distinct().order_by("-id"))
    follow_map = {}  # causa_id -> set(user_id)
    for c in causas:
        follow_map[c.id] = set(c.usuarios.values_list("id", flat=True)) & {u.id for u in member_users}
    for c in causas:
        c.followers_here = [u for u in member_users if u.id in follow_map[c.id]]
        c.non_followers = [u for u in member_users if u.id not in follow_map[c.id]]
    return render(request, "estudio/causas.html", {"org": org, "causas": causas, "members": member_users})


@manager_required
def estudio_facturacion(request):
    from datetime import timedelta

    from django.db.models import Sum
    from django.utils import timezone

    from apps.billing.models import CreditTransaction, CreditUsageLog
    from apps.billing.services import get_or_create_wallet
    from apps.billing.views import SERVICE_LABELS, TX_LABELS

    org = request.firm_org
    wallet = get_or_create_wallet(org)
    now = timezone.now()
    logs = CreditUsageLog.objects.filter(organization=org)
    month_logs = logs.filter(created_at__gte=now - timedelta(days=30))
    week_total = logs.filter(created_at__gte=now - timedelta(days=7)).aggregate(s=Sum("credits_spent"))["s"] or 0
    month_total = month_logs.aggregate(s=Sum("credits_spent"))["s"] or 0
    by_service = [
        {"label": SERVICE_LABELS.get(r["usage_type"], r["usage_type"]), "total": r["total"], "units": r["u"]}
        for r in month_logs.values("usage_type").annotate(total=Sum("credits_spent"), u=Sum("units")).order_by("-total")
    ]
    # gasto por miembro (best-effort: usa details.user_id donde esté disponible)
    emails = {u.id: u.email for u in firm.org_member_users(org)}
    by_member: dict = {}
    for lg in month_logs.only("credits_spent", "details"):
        uid = (lg.details or {}).get("user_id")
        key = emails.get(uid, "General / sin atribuir")
        by_member[key] = by_member.get(key, 0) + (lg.credits_spent or 0)
    by_member = sorted(({"email": k, "total": v} for k, v in by_member.items()), key=lambda x: -x["total"])
    txs = [
        {"label": TX_LABELS.get(t.type, t.type), "direction": t.direction, "amount": t.amount,
         "balance_after": t.balance_after, "description": t.description, "created_at": t.created_at}
        for t in CreditTransaction.objects.filter(wallet=wallet).order_by("-created_at")[:25]
    ]
    from apps.billing.views import billing_chart
    return render(request, "estudio/facturacion.html", {
        "org": org, "wallet": wallet, "week_total": week_total, "month_total": month_total,
        "by_service": by_service, "by_member": by_member, "txs": txs,
        "chart": billing_chart(org, wallet, now)})


@manager_required
def estudio_llm(request):
    from apps.llm.models import OrgLLMConfig
    org = request.firm_org
    cfg, _ = OrgLLMConfig.objects.get_or_create(organization=org)
    if request.method == "POST":
        cfg.default_provider = request.POST.get("default_provider") or cfg.default_provider
        cfg.default_tier = request.POST.get("default_tier") or cfg.default_tier
        cfg.allow_advanced_tier = bool(request.POST.get("allow_advanced_tier"))
        cfg.save()
        messages.success(request, "Configuración de IA del estudio actualizada.")
        return redirect("estudio_llm")
    return render(request, "estudio/llm.html", {
        "org": org, "cfg": cfg,
        "providers": OrgLLMConfig.PROVIDER_CHOICES, "tiers": OrgLLMConfig.TIER_CHOICES})
