"""Settings de producción."""
import os

from .base import *  # noqa: F401,F403

DEBUG = False

# TLS terminado por el proxy (Azure App Service reenvía el esquema).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True

# Estáticos servidos por WhiteNoise (comprimidos). Sin manifest para no fallar el primer
# deploy si alguna plantilla referencia un archivo ausente; luego se puede pasar a manifest.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# Azure App Service entrega el dominio de la app y termina TLS; CSRF necesita confiar en él.
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.getenv("CSRF_TRUSTED_ORIGINS", "https://*.azurewebsites.net").split(",") if o.strip()
]
