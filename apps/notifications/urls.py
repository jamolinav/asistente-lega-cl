"""URLs de la app notifications (panel de preferencias del usuario)."""
from django.urls import path

from . import views

urlpatterns = [
    path("", views.preferences, name="notif_prefs"),
]
