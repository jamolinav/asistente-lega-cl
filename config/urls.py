"""URLs raíz del proyecto."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.jobs.urls")),     # API del worker (long polling)
    path("", include("apps.mcp.urls")),          # endpoint MCP (/mcp/)
    path("chat/", include("apps.chat.urls")),
    path("causas/", include("apps.causas.urls")),
    path("facturacion/", include("apps.billing.urls")),
    path("notificaciones/", include("apps.notifications.urls")),
    path("", include("apps.accounts.urls")),
]
