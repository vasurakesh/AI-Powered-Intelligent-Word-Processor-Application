"""Test settings: SQLite in memory, local caches, eager Celery."""
import os

os.environ.setdefault("DJANGO_TESTING", "1")
os.environ.setdefault("DB_ENGINE", "sqlite")
os.environ.setdefault("SQLITE_PATH", ":memory:")
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "")

from .settings import *  # noqa: E402,F401,F403
