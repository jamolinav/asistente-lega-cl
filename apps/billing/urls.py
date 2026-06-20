from django.urls import path

from . import views

urlpatterns = [
    path("", views.my_billing, name="my_billing"),
]
