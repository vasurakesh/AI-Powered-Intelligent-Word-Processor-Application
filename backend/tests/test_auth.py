import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditLog

pytestmark = pytest.mark.django_db


def test_login_logout_flow(user):
    c = APIClient(enforce_csrf_checks=True)
    r = c.get("/api/auth/csrf/")
    assert r.status_code == 200 and r.json()["authenticated"] is False
    token = c.cookies["csrftoken"].value
    r = c.post("/api/auth/login/", {"username": "alice", "password": "Str0ng-Passw0rd!"}, format="json",
               HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 200
    assert r.json()["user"]["username"] == "alice"
    assert "settings" in r.json()
    assert AuditLog.objects.filter(action="login", user=user).exists()
    token = c.cookies["csrftoken"].value
    r = c.post("/api/auth/logout/", HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 204
    assert c.get("/api/auth/me/").status_code == 403


def test_login_requires_csrf(user):
    c = APIClient(enforce_csrf_checks=True)
    r = c.post("/api/auth/login/", {"username": "alice", "password": "Str0ng-Passw0rd!"}, format="json")
    assert r.status_code == 403


def test_failed_login_lockout(user, settings):
    settings.LOGIN_MAX_FAILED_ATTEMPTS = 3
    c = APIClient()
    for _ in range(3):
        assert c.post("/api/auth/login/", {"username": "alice", "password": "wrong"}, format="json").status_code == 400
    r = c.post("/api/auth/login/", {"username": "alice", "password": "Str0ng-Passw0rd!"}, format="json")
    assert r.status_code == 429
    assert AuditLog.objects.filter(action="login_failed").count() == 3


def test_password_change(client, user):
    r = client.post("/api/auth/password/", {"current_password": "bad", "new_password": "An0ther-Str0ng!"}, format="json")
    assert r.status_code == 400
    r = client.post("/api/auth/password/", {"current_password": "Str0ng-Passw0rd!", "new_password": "123"}, format="json")
    assert r.status_code == 400
    r = client.post("/api/auth/password/", {"current_password": "Str0ng-Passw0rd!", "new_password": "An0ther-Str0ng!"},
                    format="json")
    assert r.status_code == 200
    user.refresh_from_db()
    assert user.check_password("An0ther-Str0ng!")


def test_password_is_hashed(user):
    assert user.password.startswith(("pbkdf2_", "md5$"))
    assert "Str0ng" not in user.password


def test_user_settings_roundtrip(client):
    r = client.patch("/api/auth/settings/", {"theme": "dark", "personal_dictionary": ["Kubernetes", "Acme"]}, format="json")
    assert r.status_code == 200
    assert r.json()["theme"] == "dark"
    assert r.json()["personal_dictionary"] == ["Acme", "Kubernetes"]


def test_admin_user_management_requires_admin(client, admin_client):
    assert client.get("/api/auth/users/").status_code == 403
    r = admin_client.post("/api/auth/users/", {"username": "carol", "password": "Car0l-Secure-1", "role": "user"},
                          format="json")
    assert r.status_code == 201, r.json()
    assert "password" not in r.json()
    uid = r.json()["id"]
    r = admin_client.delete(f"/api/auth/users/{uid}/")
    assert r.status_code == 204
    r = admin_client.get(f"/api/auth/users/{uid}/")
    assert r.json()["is_active"] is False


def test_profile_update_cannot_change_role(client, user):
    r = client.patch("/api/auth/me/", {"display_name": "Alice A.", "role": "administrator"}, format="json")
    assert r.status_code == 200
    user.refresh_from_db()
    assert user.display_name == "Alice A."
    assert user.role == "user"


@pytest.mark.django_db
def test_login_from_lan_address_with_port_passes_origin_check(user, settings):
    """Behind Nginx on a non-default port, the browser Origin includes the port; Host must too."""
    from rest_framework.test import APIClient

    settings.ALLOWED_HOSTS = ["192.168.1.247"]
    settings.CSRF_TRUSTED_ORIGINS = []
    client = APIClient(enforce_csrf_checks=True, HTTP_HOST="192.168.1.247:8080")
    client.get("/api/auth/csrf/")
    token = client.cookies["csrftoken"].value
    response = client.post("/api/auth/login/", {"username": "alice", "password": "Str0ng-Passw0rd!"}, format="json",
                           HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN="http://192.168.1.247:8080",
                           HTTP_REFERER="http://192.168.1.247:8080/login")
    assert response.status_code == 200, response.content
