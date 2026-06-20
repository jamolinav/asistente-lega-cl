from django.urls import path

from . import api

urlpatterns = [
    path("mcp/", api.mcp_endpoint, name="mcp_endpoint"),
]
