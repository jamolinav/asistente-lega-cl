from django.contrib import admin

from .models import Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("id", "type", "status", "priority", "attempts", "phase", "percent", "created_at")
    list_filter = ("status", "type")
    search_fields = ("idempotency_key",)
