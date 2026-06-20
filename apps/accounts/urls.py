from django.urls import path

from . import firm_views, views

urlpatterns = [
    path("", views.home, name="home"),
    path("registro/", views.register_view, name="register"),
    path("registro/verificar/", views.verify_email_view, name="verify_email"),
    path("registro/reenviar/", views.resend_verification_view, name="resend_verification"),
    path("legal/<slug:slug>/", views.legal_doc, name="legal_doc"),
    path("ingresar/", views.EmailLoginView.as_view(), name="login"),
    path("salir/", views.logout_view, name="logout"),
    path("panel/", views.dashboard_router, name="dashboard"),
    path("cuenta/", views.account_profile, name="account_profile"),
    path("console/usuarios/", views.console_users, name="console_users"),
    path("console/usuarios/<int:pk>/clave/", views.console_user_password, name="console_user_password"),
    path("console/causas/", views.console_causas, name="console_causas"),
    path("console/margen/", views.console_margin, name="console_margin"),
    path("console/causas/<int:pk>/desvincular/", views.console_causa_unfollow, name="console_causa_unfollow"),
    path("console/causas/<int:pk>/eliminar/", views.console_causa_delete, name="console_causa_delete"),
    # Panel de estudio jurídico (rol admin/owner)
    path("estudio/equipo/", firm_views.estudio_equipo, name="estudio_equipo"),
    path("estudio/causas/", firm_views.estudio_causas, name="estudio_causas"),
    path("estudio/facturacion/", firm_views.estudio_facturacion, name="estudio_facturacion"),
    path("estudio/ia/", firm_views.estudio_llm, name="estudio_llm"),
]
