from django.contrib import admin

from .models import RagDocument, RagChunk


@admin.register(RagDocument)
class RagDocumentAdmin(admin.ModelAdmin):
    list_display = ("source_path", "causa", "status", "size_bytes", "created_at")
    list_filter = ("status",)
    search_fields = ("source_path",)
