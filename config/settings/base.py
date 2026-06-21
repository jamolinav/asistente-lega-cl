"""Settings base — asistente-legal-cl.

Configuración común a todos los entornos. Los valores sensibles se leen de
variables de entorno (.env). Ver rediseno_v2/02_documento_diseno.md.
"""
from pathlib import Path
import os

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


# Versión de la app (archivo VERSION en la raíz). Se muestra en el pie de página.
try:
    APP_VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() or "2.0.0"
except Exception:
    APP_VERSION = "2.0.0"

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]

# ── Apps ──────────────────────────────────────────────────────────────────
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.postgres",
]
THIRD_PARTY_APPS: list[str] = []
LOCAL_APPS = [
    "apps.accounts",
    "apps.billing",
    "apps.catalog",
    "apps.causas",
    "apps.rag",
    "apps.llm",
    "apps.mcp",
    "apps.chat",
    "apps.jobs",
    "apps.scraping",
    "apps.notifications",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # estáticos (debe ir justo tras SecurityMiddleware)
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.accounts.context_processors.nav_flags",
            ],
        },
    },
]

# ── Base de datos: PostgreSQL + pgvector (on-premise) ──────────────────────
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "asistente_legal"),
        "USER": os.getenv("POSTGRES_USER", "asistente"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "asistente"),
        "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        # sslmode: en Azure, el App Service llega al Postgres por el túnel (Hybrid Connection +
        # azbridge), ya cifrado por el Relay. El SSL a nivel Postgres estorba ese handshake
        # ("invalid response to SSL negotiation") → POSTGRES_SSLMODE=disable en producción.
        # Local/dev: "prefer" (intenta y cae a texto plano).
        "OPTIONS": {
            # Tras el túnel, además del SSL hay que evitar la pre-negociación GSSAPI: libpq la
            # intenta antes del startup y el Relay la corrompe ("expected authentication request").
            "sslmode": os.getenv("POSTGRES_SSLMODE", "prefer"),
            "gssencmode": os.getenv("POSTGRES_GSSENCMODE", "prefer"),
        },
        # Reusa conexiones para amortiguar la latencia del cruce Brasil↔Chile.
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"
# Tras iniciar sesión, al dashboard (el home dejó de redirigir para ser accesible a logueados).
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "/"

# ── Dominio (placeholders; detalle en el documento de diseño) ──────────────
# LLM: el sistema decide por tarea vía tiers; proveedor default = Claude Sonnet.
LLM_DEFAULT_PROVIDER = os.getenv("LLM_DEFAULT_PROVIDER", "anthropic")
LLM_TIER_MODELS = {
    "fast":     {"anthropic": "claude-haiku-4-5", "openai": "gpt-4o-mini"},
    "standard": {"anthropic": "claude-sonnet-4-6", "openai": "gpt-4.1"},
    "advanced": {"anthropic": "claude-opus-4-8",  "openai": "gpt-4.1"},
}
# Precios de referencia por modelo (USD por MILLÓN de tokens) para ESTIMAR el costo real
# de cada llamada (input/output). NO es lo que se cobra al usuario; sirve para medir el
# margen (lo cobrado vs lo que costó la IA). Ajusta cuando cambien los precios del proveedor.
LLM_MODEL_PRICES = {
    "claude-opus-4-8":   {"in": 5.0,  "out": 25.0},
    "claude-sonnet-4-6": {"in": 3.0,  "out": 15.0},
    "claude-haiku-4-5":  {"in": 1.0,  "out": 5.0},
    "gpt-4.1":           {"in": 2.0,  "out": 8.0},
    "gpt-4o-mini":       {"in": 0.15, "out": 0.60},
}
EMBEDDINGS_PROVIDER = os.getenv("EMBEDDINGS_PROVIDER", "local")
EMBEDDINGS_MODEL = os.getenv("EMBEDDINGS_MODEL", "BAAI/bge-m3")
EMBEDDINGS_DIM = int(os.getenv("EMBEDDINGS_DIM", "1024"))

# OCR (PDF escaneados) + detección de fechas relevantes (audiencias) con recorte de imagen.
OCR_ENABLED = env_bool("OCR_ENABLED", True)        # requiere Tesseract instalado
OCR_LANG = os.getenv("OCR_LANG", "spa")            # idioma de Tesseract (instala 'spa')
OCR_DPI = int(os.getenv("OCR_DPI", "200"))
OCR_MAX_PAGES = int(os.getenv("OCR_MAX_PAGES", "40"))
SNIPPET_DPI = int(os.getenv("SNIPPET_DPI", "200"))  # resolución del recorte (la "foto" del dato)
DETECT_FECHAS = env_bool("DETECT_FECHAS", True)     # detectar fechas de audiencia en los PDF

# Billing: regalo inicial configurable.
WELCOME_CREDIT_ENABLED = env_bool("WELCOME_CREDIT_ENABLED", True)
WELCOME_CREDIT_AMOUNT = float(os.getenv("WELCOME_CREDIT_AMOUNT", "100"))
WELCOME_CREDIT_CURRENCY = os.getenv("WELCOME_CREDIT_CURRENCY", "USD")
REQUIRE_POSITIVE_CREDIT = env_bool("REQUIRE_POSITIVE_CREDIT", True)

# ── Cola de Jobs / worker (long polling) ───────────────────────────────────
WORKER_API_TOKEN = os.getenv("WORKER_API_TOKEN", "dev-worker-token")
JOB_VISIBILITY_SECONDS = int(os.getenv("JOB_VISIBILITY_SECONDS", "600"))
LONGPOLL_HOLD_SECONDS = int(os.getenv("LONGPOLL_HOLD_SECONDS", "30"))  # < 230s de App Service
LONGPOLL_HOLD_MAX = 45

# Chat: modo asíncrono (2 sitios: el web encola, el worker on-premise procesa).
#   CHAT_ASYNC=False (dev/single-node) → el chat responde inline (sin worker).
#   CHAT_ASYNC=True  (producción)       → encola Job + el front hace polling del progreso.
CHAT_ASYNC = env_bool("CHAT_ASYNC", False)
# Tope de tokens de SALIDA por respuesta del chat. 1024 era muy bajo y cortaba análisis
# largos (cross-causa con tablas) a media respuesta. 4096 da espacio para respuestas ricas.
CHAT_MAX_TOKENS = int(os.getenv("CHAT_MAX_TOKENS", "4096"))
# Si el worker no late hace más de N segundos, on-premise se considera caído y se bloquean preguntas.
WORKER_HEARTBEAT_MAX_AGE = int(os.getenv("WORKER_HEARTBEAT_MAX_AGE", "120"))

# Scraping asíncrono: el botón "Procesar PJUD" encola un Job que procesa el worker on-premise
# (en la nube/App Service no hay navegador ni salida a PJUD). En dev (web=worker con Chrome real)
# puede ir inline (False). En Azure: SCRAPE_ASYNC=true.
SCRAPE_ASYNC = env_bool("SCRAPE_ASYNC", False)

# Carpeta on-premise donde el worker guarda los PDFs descargados de PJUD.
PDF_STORAGE_ROOT = os.getenv("PDF_STORAGE_ROOT", str(BASE_DIR / "storage" / "pjud"))

# Scraping: reintentos ante inestabilidad de PJUD (sin martillar el portal).
SCRAPER_RETRIES = int(os.getenv("SCRAPER_RETRIES", "3"))
SCRAPER_RETRY_DELAY = int(os.getenv("SCRAPER_RETRY_DELAY", "30"))
# PJUD bloquea/no carga en modo HEADLESS → por defecto se scrapea con navegador VISIBLE.
# En un servidor sin pantalla, usa un display virtual: `xvfb-run python manage.py ...`.
SCRAPER_HEADLESS = env_bool("SCRAPER_HEADLESS", False)
# PJUD también detecta el Chromium empaquetado de Playwright. Usar el CHROME REAL instalado
# (como hace Selenium) evade esa protección. "chrome" = Google Chrome del sistema;
# "msedge" = Edge; "" = Chromium incluido. Requiere ese navegador instalado.
SCRAPER_BROWSER_CHANNEL = os.getenv("SCRAPER_BROWSER_CHANNEL", "chrome")
# Sesión: nº de causas que comparten un mismo navegador antes de reciclarlo (cerrar+reabrir).
# Reusar el navegador evita el arranque en frío por causa; reciclar cada N acota memoria y
# refresca la sesión/cookies. 0/1 = un navegador por causa (comportamiento antiguo).
SCRAPER_SESSION_BATCH = int(os.getenv("SCRAPER_SESSION_BATCH", "10"))

# Causa global compartida: ventana mínima de frescura para NO re-scrapear una causa
# que otro seguidor ya actualizó hace poco (deduplicación del procesamiento físico).
# El cobro por cadencia de cada usuario es independiente de esta ventana.
CAUSA_MIN_REFRESH_SECONDS = int(os.getenv("CAUSA_MIN_REFRESH_SECONDS", str(6 * 3600)))

# Importación masiva con IA: tope de caracteres del texto pegado (evita llamadas LLM
# enormes/colgadas con volcados de BD u otra "basura"). Se trunca con aviso si se excede.
CAUSA_IMPORT_MAX_CHARS = int(os.getenv("CAUSA_IMPORT_MAX_CHARS", "12000"))

# URL pública de la app (para enlaces en correos: agenda, digests, verificación).
APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")

# ── Email (verificación de cuenta y digests) ───────────────────────────────
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "no-reply@asistente-legal.cl")
# Si hay credenciales SMTP → envía de verdad; si no → imprime en consola (dev).
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST_USER
    else "django.core.mail.backends.console.EmailBackend",
)
