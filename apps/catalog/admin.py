from django.contrib import admin

from .models import Competencia, Corte, Tribunal, LibroTipo


@admin.register(Competencia)
class CompetenciaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "codigo", "activa")


@admin.register(Corte)
class CorteAdmin(admin.ModelAdmin):
    list_display = ("nombre", "competencia", "pjud_value")
    list_filter = ("competencia",)
    search_fields = ("nombre",)


@admin.register(Tribunal)
class TribunalAdmin(admin.ModelAdmin):
    list_display = ("nombre", "corte", "competencia", "pjud_value")
    list_filter = ("competencia",)
    search_fields = ("nombre",)


@admin.register(LibroTipo)
class LibroTipoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "competencia", "pjud_value")
    list_filter = ("competencia",)
