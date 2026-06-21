from django.urls import path

from . import views

urlpatterns = [
    path("", views.mis_causas, name="causas_list"),
    path("agregar/", views.agregar_causa, name="causas_add"),
    path("masivo/", views.causas_bulk, name="causas_bulk"),
    path("importar/", views.import_causas, name="causas_import"),
    path("importar/confirmar/", views.import_confirm, name="causas_import_confirm"),
    path("<int:pk>/procesar/", views.procesar_causa, name="causas_procesar"),
    path("<int:pk>/estado/", views.causa_state, name="causa_state"),
    path("<int:pk>/frecuencia/", views.set_causa_frequency, name="causas_frecuencia"),
    path("<int:pk>/ia/", views.toggle_causa_ai, name="causas_toggle_ia"),
    path("<int:pk>/dejar/", views.unfollow_causa, name="causas_unfollow"),
    path("fecha/<int:pk>/imagen/", views.fecha_snippet, name="fecha_snippet"),
    path("agenda/", views.agenda, name="agenda"),
    path("agenda/evento/<int:pk>/borrar/", views.agenda_evento_borrar, name="agenda_evento_borrar"),
]
