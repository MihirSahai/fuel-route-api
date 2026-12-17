"""Django settings. Everything a deployment might change is read from the environment."""

import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")  # optional; real environment variables win


def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


# No secret is committed. The API keeps no sessions or signed data, so a per-process key is safe locally.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or get_random_secret_key()
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "stations",
    "trips",
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",  # a coast-to-coast answer is ~78 KB, ~20 KB gzipped
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Project data (spec 01) ---
DATA_DIR = BASE_DIR / "data"
FUEL_PRICES_CSV = DATA_DIR / "fuel-prices-for-be-assessment.csv"
REFERENCE_DATA_DIR = DATA_DIR / "reference"

# --- Routing and locations (spec 02) ---
ORS_API_KEY = os.environ.get("ORS_API_KEY", "").strip()  # optional: enables OpenRouteService truck routing
ORS_BASE_URL = os.environ.get("ORS_BASE_URL", "https://api.openrouteservice.org")
OSRM_BASE_URL = os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org")
ONLINE_GEOCODING_ENABLED = env_bool("ONLINE_GEOCODING_ENABLED", True)
ROUTING_CONNECT_TIMEOUT_SECONDS = float(os.environ.get("ROUTING_CONNECT_TIMEOUT_SECONDS", "5"))
ROUTING_READ_TIMEOUT_SECONDS = float(os.environ.get("ROUTING_READ_TIMEOUT_SECONDS", "25"))
MAX_EXTERNAL_CALLS = 3  # the brief: "one call is ideal, two or three is acceptable"

# --- Fuel model (spec 00 and spec 04) ---
TANK_RANGE_MILES = 500.0  # the brief: "maximum range of 500 miles"
MILES_PER_GALLON = 10.0  # the brief: "10 miles per gallon"
# Charged per stop while choosing stops (about 15 minutes of driver time), so the plan doesn't stop to
# save a few cents. Not part of the fuel cost reported. A request may override it; 0 = cheapest fuel bill.
DEFAULT_STOP_COST_USD = float(os.environ.get("DEFAULT_STOP_COST_USD", "10"))

# --- API (spec 05) ---
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],  # public demo API
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "trips.api_errors.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Fuel Route API",
    "DESCRIPTION": (
        "Plans a truck route between two places in the contiguous USA and picks the cheapest fuel stops "
        "for a 500-mile range at 10 mpg, using one external routing call."
    ),
    "VERSION": "1.0.0",
    # Pinned rather than @latest, so a new Swagger UI release can't break the docs page.
    "SWAGGER_UI_DIST": "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0",
    "SWAGGER_UI_FAVICON_HREF": "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0/favicon-32x32.png",
    "SWAGGER_UI_SETTINGS": {"tryItOutEnabled": True, "displayRequestDuration": True, "deepLinking": True},
}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"trips": {"handlers": ["console"], "level": "INFO"}},
}

# --- Map and caching (specs 06 and 07) ---
# In-process memory by default (nothing to install). Set REDIS_URL (and `pip install redis`) to share
# the cache between server processes.
if REDIS_URL := os.environ.get("REDIS_URL", "").strip():
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "fuel-route",
            "OPTIONS": {"MAX_ENTRIES": 300},
        }
    }
PLAN_CACHE_SECONDS = 24 * 3600  # answers, and how long a plan's map_url keeps working
ROUTE_CACHE_SECONDS = 7 * 24 * 3600  # roads change slowly
GEOCODE_CACHE_SECONDS = 30 * 24 * 3600
