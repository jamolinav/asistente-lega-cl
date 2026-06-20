from django.contrib import admin

from .models import McpApiToken


@admin.register(McpApiToken)
class McpApiTokenAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "is_active", "created_at")
    readonly_fields = ("token",)
