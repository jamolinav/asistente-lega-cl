"""Settings de desarrollo."""
from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "0.0.0.0"]
# El backend de email lo decide base.py según haya o no credenciales SMTP en .env.
