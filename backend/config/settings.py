"""
Django settings for the AI-Powered Intelligent Word Processor.

All configuration is read from environment variables so the same image can be
used for development, testing and fully offline production deployments.
No setting in this file contacts the internet.
"""
from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return int(value) if value not in (None, "") else default


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or env_bool("DJANGO_TESTING", False):
        SECRET_KEY = "insecure-development-key-change-me"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set in production.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost,http://127.0.0.1")

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "channels",
    "apps.common",
    "apps.accounts",
    "apps.doctemplates",
    "apps.audit",
    "apps.documents",
    "apps.docio",
    "apps.ai",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.SessionTrackingMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.RequestLoggingMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
if env("DB_ENGINE", "postgres") == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": env("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB", "wordprocessor"),
            "USER": env("POSTGRES_USER", "wordprocessor"),
            "PASSWORD": env("POSTGRES_PASSWORD", "wordprocessor"),
            "HOST": env("POSTGRES_HOST", "localhost"),
            "PORT": env("POSTGRES_PORT", "5432"),
            # The app runs under ASGI, where sync views execute in a thread pool. Persistent per-thread
            # connections (CONN_MAX_AGE) would exhaust PostgreSQL, so a bounded psycopg pool is used instead.
            "CONN_MAX_AGE": 0,
            "OPTIONS": {
                "pool": {
                    "min_size": env_int("POSTGRES_POOL_MIN_SIZE", 2),
                    "max_size": env_int("POSTGRES_POOL_MAX_SIZE", 10),
                    "timeout": env_int("POSTGRES_POOL_TIMEOUT", 30),
                },
            },
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.UserMaster"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Argon2 is not bundled; PBKDF2-SHA256 with a high iteration count is Django's
# secure default and needs no extra native dependency.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]
if env_bool("DJANGO_TESTING", False):
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/django-static/"
STATIC_ROOT = Path(env("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
MEDIA_ROOT = Path(env("DOCUMENT_STORAGE_ROOT", str(BASE_DIR / "document_storage")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# --------------------------------------------------------------------------
# Redis / cache / channels / celery
# --------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", "")

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
            "KEY_PREFIX": "wp",
        }
    }
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            # redis-py 8 times out socket reads after 5 s by default, the same as channels-redis's blocking
            # receive, which dropped every idle WebSocket (AI and co-editing) every few seconds.
            "CONFIG": {"hosts": [{"address": REDIS_URL, "socket_timeout": 30}]},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL or "memory://")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", REDIS_URL or "cache+memory://")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", not bool(REDIS_URL))
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "prune-old-versions": {"task": "apps.documents.tasks.prune_old_versions", "schedule": 6 * 3600},
    "prune-ai-logs": {"task": "apps.ai.tasks.prune_ai_request_logs", "schedule": 24 * 3600},
}

# --------------------------------------------------------------------------
# Sessions & security
# --------------------------------------------------------------------------
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = env_int("SESSION_COOKIE_AGE", 8 * 3600)
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # SPA must read the token to send X-CSRFToken
SESSION_COOKIE_SECURE = env_bool("SECURE_COOKIES", False)
CSRF_COOKIE_SECURE = env_bool("SECURE_COOKIES", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "SAMEORIGIN"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

LOGIN_MAX_FAILED_ATTEMPTS = env_int("LOGIN_MAX_FAILED_ATTEMPTS", 5)
LOGIN_LOCKOUT_SECONDS = env_int("LOGIN_LOCKOUT_SECONDS", 15 * 60)

# Upper bound for request bodies (uploads are additionally validated against
# the administrator-configured limit in AISettings / app settings).
DATA_UPLOAD_MAX_MEMORY_SIZE = env_int("DATA_UPLOAD_MAX_MEMORY_SIZE", 60 * 1024 * 1024)
FILE_UPLOAD_MAX_MEMORY_SIZE = env_int("FILE_UPLOAD_MAX_MEMORY_SIZE", 10 * 1024 * 1024)

# --------------------------------------------------------------------------
# REST framework
# --------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": env("THROTTLE_USER", "20000/hour"),
        "anon": env("THROTTLE_ANON", "120/hour"),
        "login": env("THROTTLE_LOGIN", "30/hour"),
        "ai": env("THROTTLE_AI", "30000/hour"),  # real-time suggestions fire on typing pauses
        "upload": env("THROTTLE_UPLOAD", "120/hour"),
    },
    "EXCEPTION_HANDLER": "apps.common.exceptions.api_exception_handler",
    "URL_FORMAT_OVERRIDE": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
if DEBUG:
    REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"].append("rest_framework.renderers.BrowsableAPIRenderer")

# --------------------------------------------------------------------------
# Application defaults (administrators can override most at runtime)
# --------------------------------------------------------------------------
APP_DEFAULTS = {
    "AI_PROVIDER": env("AI_PROVIDER", "builtin"),
    "AI_MODEL": env("AI_MODEL", ""),
    "AI_API_ENDPOINT": env("AI_API_ENDPOINT", ""),
    "AI_LOCAL_SERVER_URL": env("AI_LOCAL_SERVER_URL", "http://ollama:11434"),
    "AI_API_KEY": env("AI_API_KEY", ""),
    "GRAMMAR_PROVIDER": env("GRAMMAR_PROVIDER", "builtin"),
    "LANGUAGETOOL_URL": env("LANGUAGETOOL_URL", "http://languagetool:8010"),
    "MAX_UPLOAD_MB": env_int("MAX_UPLOAD_MB", 25),
}
# Offline guard: AI endpoints must resolve to private / loopback / docker
# service addresses unless explicitly allowed.
AI_ALLOW_EXTERNAL_ENDPOINTS = env_bool("AI_ALLOW_EXTERNAL_ENDPOINTS", False)
AI_REQUEST_TIMEOUT = env_int("AI_REQUEST_TIMEOUT", 60)
AI_CACHE_SECONDS = env_int("AI_CACHE_SECONDS", 3600)
SETTINGS_ENCRYPTION_KEY = env("SETTINGS_ENCRYPTION_KEY", "")
MAX_VERSIONS_PER_DOCUMENT = env_int("MAX_VERSIONS_PER_DOCUMENT", 200)
AI_LOG_RETENTION_DAYS = env_int("AI_LOG_RETENTION_DAYS", 90)

# Offline dictation (speech-to-text). vosk = model inside the backend (default); whisper = a Whisper
# server on the local network (OpenAI-compatible /v1/audio/transcriptions); off = disabled.
SPEECH_ENGINE = env("SPEECH_ENGINE", "vosk")
VOSK_MODEL_PATH = env("VOSK_MODEL_PATH", str(BASE_DIR / "speech-models" / "vosk"))
SPEECH_WHISPER_URL = env("SPEECH_WHISPER_URL", "")
SPEECH_WHISPER_MODEL = env("SPEECH_WHISPER_MODEL", "whisper-1")
SPEECH_LANGUAGE = env("SPEECH_LANGUAGE", "en")
SPEECH_MAX_SESSIONS = env_int("SPEECH_MAX_SESSIONS", 8)  # simultaneous dictation streams per backend worker
SPEECH_MAX_SESSION_SECONDS = env_int("SPEECH_MAX_SESSION_SECONDS", 3600)
# Published HTTPS port of the bundled Nginx; the editor links to it when the page was opened over plain HTTP,
# where browsers block the microphone.
PUBLIC_HTTPS_PORT = env("HTTPS_PORT", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "apps": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO"), "propagate": False},
    },
}
