from django.contrib import admin

from .models import OrgLLMConfig


@admin.register(OrgLLMConfig)
class OrgLLMConfigAdmin(admin.ModelAdmin):
    list_display = ("organization", "default_provider", "default_tier", "allow_advanced_tier")
