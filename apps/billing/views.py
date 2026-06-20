"""Vistas de facturación por organización (visible para admin y users del tenant)."""
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

SERVICE_LABELS = {
    "chat_answer": "Chat con IA",
    "causa_onboarding": "Alta de causa",
    "causa_update": "Actualización de causa",
    "tramite_ai_analysis": "Análisis IA de trámite",
    "email_notification": "Notificación por correo",
    "whatsapp_notification": "Notificación WhatsApp",
}
TX_LABELS = {"grant": "Regalo", "top_up": "Recarga", "usage": "Uso", "adjustment": "Ajuste", "refund": "Reembolso"}


def _org(user):
    from apps.accounts.services import get_or_create_primary_org
    return get_or_create_primary_org(user)


def billing_chart(org, wallet, now, *, days=30):
    """Series para el gráfico de facturación (últimos `days` días, por día):
    gastos apilados por tipo de servicio + abonos (créditos). Montos como float (JSON)."""
    from collections import defaultdict
    from .models import CreditTransaction, CreditUsageLog

    start = (now - timedelta(days=days - 1)).date()
    labels = [start + timedelta(days=i) for i in range(days)]
    idx = {d: i for i, d in enumerate(labels)}

    gastos = defaultdict(lambda: [0.0] * days)  # usage_type -> [monto por día]
    for r in (CreditUsageLog.objects.filter(organization=org, created_at__date__gte=start)
              .values("usage_type", "created_at__date").annotate(t=Sum("credits_spent"))):
        i = idx.get(r["created_at__date"])
        if i is not None:
            gastos[r["usage_type"]][i] += float(r["t"] or 0)

    abonos = [0.0] * days
    for r in (CreditTransaction.objects.filter(wallet=wallet, direction="credit", created_at__date__gte=start)
              .values("created_at__date").annotate(t=Sum("amount"))):
        i = idx.get(r["created_at__date"])
        if i is not None:
            abonos[i] += float(r["t"] or 0)

    servicios = [{"label": SERVICE_LABELS.get(k, k), "data": v}
                 for k, v in sorted(gastos.items()) if any(v)]
    return {
        "labels": [d.strftime("%d/%m") for d in labels],
        "servicios": servicios,
        "abonos": abonos,
        "currency": wallet.currency,
        "has_data": bool(servicios) or any(abonos),
    }


@login_required
def my_billing(request):
    from .models import CreditTransaction, CreditUsageLog
    from .services import get_or_create_wallet

    org = _org(request.user)
    wallet = get_or_create_wallet(org)
    now = timezone.now()
    logs = CreditUsageLog.objects.filter(organization=org)
    week_total = logs.filter(created_at__gte=now - timedelta(days=7)).aggregate(s=Sum("credits_spent"))["s"] or 0
    month_total = logs.filter(created_at__gte=now - timedelta(days=30)).aggregate(s=Sum("credits_spent"))["s"] or 0
    by_service = [
        {"label": SERVICE_LABELS.get(r["usage_type"], r["usage_type"]), "total": r["total"], "units": r["u"]}
        for r in logs.filter(created_at__gte=now - timedelta(days=30))
        .values("usage_type").annotate(total=Sum("credits_spent"), u=Sum("units")).order_by("-total")
    ]
    txs = [
        {"label": TX_LABELS.get(t.type, t.type), "direction": t.direction, "amount": t.amount,
         "balance_after": t.balance_after, "description": t.description, "created_at": t.created_at}
        for t in CreditTransaction.objects.filter(wallet=wallet).order_by("-created_at")[:25]
    ]
    return render(request, "billing/my_billing.html", {
        "org": org, "wallet": wallet, "week_total": week_total, "month_total": month_total,
        "by_service": by_service, "txs": txs, "chart": billing_chart(org, wallet, now)})
