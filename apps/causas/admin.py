from django.contrib import admin

from .models import (
    Causa, ParteCanonica, Cuaderno, Historia, Litigante,
    Notificacion, EscritoPorResolver, Exhorto, Anexo, InformacionReceptor,
    FechaRelevante, AgendaConfig, EventoAgenda,
)


class LitiganteInline(admin.TabularInline):
    model = Litigante
    extra = 0


class CuadernoInline(admin.TabularInline):
    model = Cuaderno
    extra = 0


@admin.register(Causa)
class CausaAdmin(admin.ModelAdmin):
    list_display = ("rit", "caratulado", "organization", "status", "tribunal", "last_updated_at")
    list_filter = ("status", "competencia")
    search_fields = ("rit", "caratulado")
    inlines = [CuadernoInline, LitiganteInline]


@admin.register(ParteCanonica)
class ParteCanonicaAdmin(admin.ModelAdmin):
    list_display = ("rut", "nombre_normalizado", "organization", "persona")
    search_fields = ("rut", "nombre_normalizado")


@admin.register(FechaRelevante)
class FechaRelevanteAdmin(admin.ModelAdmin):
    list_display = ("causa", "tipo", "fecha", "fecha_texto", "via_ocr", "page")
    list_filter = ("tipo", "via_ocr")
    search_fields = ("causa__rit", "causa__caratulado", "fecha_texto")


@admin.register(AgendaConfig)
class AgendaConfigAdmin(admin.ModelAdmin):
    list_display = ("user", "enabled", "notificar_email", "dias_aviso", "tipos_excluidos", "updated_at")
    list_filter = ("enabled", "notificar_email")
    search_fields = ("user__email",)


@admin.register(EventoAgenda)
class EventoAgendaAdmin(admin.ModelAdmin):
    list_display = ("user", "fecha", "tipo", "causa", "origen", "activo", "avisos_enviados")
    list_filter = ("origen", "activo", "tipo")
    search_fields = ("user__email", "causa__rit", "causa__caratulado", "titulo")
    date_hierarchy = "fecha"


admin.site.register(Historia)
admin.site.register(Litigante)
admin.site.register(Notificacion)
admin.site.register(Exhorto)
