from django.contrib import admin

from .models import (
    BillingSettings, CreditWallet, ServiceTariff, Payment,
    CreditTransaction, CreditUsageLog,
)


@admin.register(CreditWallet)
class CreditWalletAdmin(admin.ModelAdmin):
    list_display = ("organization", "balance", "currency", "is_active")
    search_fields = ("organization__name",)


@admin.register(ServiceTariff)
class ServiceTariffAdmin(admin.ModelAdmin):
    list_display = ("key", "nombre", "unit", "base_cost", "markup_pct", "price", "is_active")
    list_editable = ("base_cost", "markup_pct", "price", "is_active")


@admin.register(CreditTransaction)
class CreditTransactionAdmin(admin.ModelAdmin):
    list_display = ("wallet", "type", "direction", "amount", "balance_after", "created_at")
    list_filter = ("type", "direction")


admin.site.register(BillingSettings)
admin.site.register(Payment)
admin.site.register(CreditUsageLog)
