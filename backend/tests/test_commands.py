import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import UserMaster
from apps.documents.models import DocumentMaster, DocumentSharing

pytestmark = pytest.mark.django_db


def test_ensure_admin_creates_once(monkeypatch):
    call_command("ensure_admin", username="root1", password="Very-Str0ng-Pass!")
    user = UserMaster.objects.get(username="root1")
    assert user.is_administrator and user.check_password("Very-Str0ng-Pass!")
    # Running again never overwrites the existing account.
    call_command("ensure_admin", username="root1", password="Another-Passw0rd!")
    user.refresh_from_db()
    assert user.check_password("Very-Str0ng-Pass!")


def test_ensure_admin_rejects_short_password():
    with pytest.raises(CommandError):
        call_command("ensure_admin", username="root2", password="short")


def test_seed_demo_is_idempotent():
    call_command("seed_demo")
    count = DocumentMaster.objects.count()
    assert count >= 8
    assert DocumentSharing.objects.count() == 1
    call_command("seed_demo")
    assert DocumentMaster.objects.count() == count
