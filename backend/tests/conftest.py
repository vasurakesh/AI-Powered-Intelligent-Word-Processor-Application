import os

os.environ.setdefault("DJANGO_TESTING", "1")
os.environ.setdefault("DB_ENGINE", "sqlite")
os.environ.setdefault("SQLITE_PATH", ":memory:")

import pytest  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402


@pytest.fixture(autouse=True)
def _media_root(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path / "storage"
    from django.core.cache import cache

    cache.clear()


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(username="alice", password="Str0ng-Passw0rd!", email="alice@example.test")


@pytest.fixture
def other_user(db, django_user_model):
    return django_user_model.objects.create_user(username="bob", password="Str0ng-Passw0rd!")


@pytest.fixture
def admin_user(db, django_user_model):
    return django_user_model.objects.create_user(username="admin1", password="Str0ng-Passw0rd!", role="administrator")


@pytest.fixture
def client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def other_client(other_user):
    c = APIClient()
    c.force_authenticate(other_user)
    return c


@pytest.fixture
def admin_client(admin_user):
    c = APIClient()
    c.force_authenticate(admin_user)
    return c
