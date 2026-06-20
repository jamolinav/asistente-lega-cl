"""Settings de producción."""
from .base import *  # noqa: F401,F403

DEBUG = False

# TLS terminado por el proxy (Azure App Service reenvía el esquema).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
