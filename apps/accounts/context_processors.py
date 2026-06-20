"""Context processors: banderas de navegación (panel de estudio)."""


def nav_flags(request):
    from django.conf import settings
    ctx = {"app_version": getattr(settings, "APP_VERSION", "")}  # para el pie (siempre)
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return ctx
    try:
        from .firm import manager_org
        ctx["nav_manager_org"] = manager_org(user)
    except Exception:  # noqa: BLE001
        pass
    return ctx
