import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")

import django

django.setup()

import pytest
from django.contrib.auth.hashers import make_password
from django.test import override_settings
from rest_framework.test import APIClient


pytestmark = pytest.mark.django_db


def test_cors_allows_credentialed_cross_origin_api_headers(settings):
    origin = settings.CORS_ALLOWED_ORIGINS[0]
    response = APIClient().options(
        "/api/auth/mode",
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-csrftoken,x-dns-mode",
    )

    allowed_headers = {header.strip().lower() for header in response["Access-Control-Allow-Headers"].split(",")}
    assert response.status_code == 200
    assert response["Access-Control-Allow-Origin"] == origin
    assert response["Access-Control-Allow-Credentials"] == "true"
    assert {"content-type", "x-csrftoken", "x-dns-mode"}.issubset(allowed_headers)
    assert origin in settings.CSRF_TRUSTED_ORIGINS


@override_settings(
    APP_AUTH_REQUIRED=True,
    APP_LOGIN_USERNAME="admin",
    APP_LOGIN_PASSWORD_HASH=make_password("correct horse battery staple"),
    APP_LOGIN_DISPLAY_NAME="管理员",
    DNS_DEFAULT_DEMO_MODE=False,
)
def test_protected_api_requires_login_and_login_returns_user():
    client = APIClient()

    assert client.get("/api/providers").status_code == 401
    assert client.get("/api/health").status_code == 200
    response = client.post(
        "/api/auth/login",
        {"username": "admin", "password": "correct horse battery staple"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json() == {
        "authenticated": True,
        "demo_mode": False,
        "login_required": True,
        "user": {"username": "admin", "display_name": "管理员"},
    }
    assert client.get("/api/providers").status_code == 200


@override_settings(
    APP_AUTH_REQUIRED=True,
    APP_LOGIN_USERNAME="admin",
    APP_LOGIN_PASSWORD_HASH=make_password("correct horse battery staple"),
)
def test_invalid_login_does_not_create_authenticated_session():
    client = APIClient()
    response = client.post(
        "/api/auth/login",
        {"username": "admin", "password": "wrong"},
        format="json",
    )

    assert response.status_code == 401
    assert client.get("/api/auth/me").status_code == 401


@override_settings(
    APP_AUTH_REQUIRED=True,
    APP_LOGIN_USERNAME="admin",
    APP_LOGIN_PASSWORD_HASH=make_password("test-session-password"),
    SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
    DNS_DEFAULT_DEMO_MODE=False,
)
def test_https_session_and_csrf_protect_business_writes():
    client = APIClient(enforce_csrf_checks=True)
    origin = {"HTTP_X_FORWARDED_PROTO": "https", "HTTP_ORIGIN": "https://testserver", "HTTP_HOST": "testserver"}
    login = {"username": "admin", "password": "test-session-password"}
    assert client.get("/api/accounts").status_code == 401
    assert client.get("/api/oauth/cloudflare/callback").status_code == 401
    assert client.post("/api/auth/login", login, format="json", **origin).status_code == 403
    token = client.get("/api/csrf").json()["csrf_token"]
    result = client.post("/api/auth/login", login, format="json", HTTP_X_CSRFTOKEN=token, **origin)
    assert result.status_code == 200
    assert result.cookies["sessionid"]["secure"] and result.cookies["sessionid"]["httponly"]
    assert result.cookies["csrftoken"]["secure"]
    assert client.post("/api/accounts", {}, format="json", **origin).status_code == 403
    assert client.post("/api/accounts", {}, format="json", HTTP_X_CSRFTOKEN=token, **origin).status_code == 403
    headers = {**origin, "HTTP_X_CSRFTOKEN": client.get("/api/csrf").json()["csrf_token"]}
    foreign = {**headers, "HTTP_ORIGIN": "https://other.example"}
    assert client.post("/api/accounts", {}, format="json", **foreign).status_code == 403
    assert client.post("/api/accounts", {}, format="json", **headers).status_code == 400
    assert client.post("/api/auth/logout", **headers).status_code == 200
    assert client.get("/api/accounts").status_code == 401


@override_settings(
    APP_AUTH_REQUIRED=True,
    APP_LOGIN_USERNAME="admin",
    APP_LOGIN_PASSWORD_HASH=make_password("test-session-password"),
    DNS_DEFAULT_DEMO_MODE=False,
)
def test_demo_mode_is_session_scoped_and_cannot_write_real_accounts(monkeypatch):
    from backend.accounts.models import ProviderAccount
    from backend.app.config import Settings
    from backend.app.service import DNSService
    from backend.dns_api import services
    from backend.dns_api.account_service import AccountService

    config = Settings(godaddy_demo_mode=False, account_encryption_key="test-encryption")
    monkeypatch.setattr(services, "service", DNSService(config))
    monkeypatch.setattr(services, "account_service", AccountService(config))
    client, other = APIClient(enforce_csrf_checks=True), APIClient()
    switch = "/api/auth/mode"
    assert client.post(switch, {"demo_mode": False}, format="json").status_code == 401

    def post(path, data, mode=None):
        token = client.get("/api/csrf").json()["csrf_token"]
        extra = {"HTTP_X_DNS_MODE": mode} if mode else {}
        return client.post(path, data, format="json", HTTP_X_CSRFTOKEN=token, **extra)

    login = {"username": "admin", "password": "test-session-password"}
    assert not post("/api/auth/login", login).json()["demo_mode"]
    assert other.post("/api/auth/login", login, format="json").status_code == 200
    assert client.post(switch, {"demo_mode": True}, format="json").status_code == 403
    assert post(switch, {"demo_mode": "false"}).status_code == 400
    assert post(switch, {"demo_mode": True}).json()["demo_mode"]
    assert client.get("/api/auth/me").json()["demo_mode"]
    assert client.get("/api/accounts").json()[0]["id"] == "demo"
    assert other.get("/api/accounts").json() == []
    assert client.get("/api/accounts", HTTP_X_DNS_MODE="real").status_code == 409
    assert post("/api/accounts", {}, "demo").status_code == 405
    assert post("/api/oauth/cloudflare/start", {}, "demo").status_code == 404
    assert client.get("/api/oauth/cloudflare/callback").status_code == 404
    assert client.get("/api/accounts/real/zones").status_code == 404
    path = "/api/accounts/demo/zones/example.com/records"
    draft = {"name": "trial", "type": "A", "content": "192.0.2.1", "ttl": 600}
    assert post(path, draft, "demo").status_code == 201
    assert client.get(path).json()[0]["content"] == draft["content"]
    assert not ProviderAccount.objects.exists()
    assert not post(switch, {"demo_mode": False}).json()["demo_mode"]
    info = client.get("/api/auth/me").json()
    assert not info["demo_mode"] and info["authenticated"]
    assert client.get("/api/accounts").json() == []
    assert client.get("/api/activity").json() == []
    assert post("/api/domains/example.com/records", {}, "demo").status_code == 409
    assert post(switch, {"demo_mode": True}).json()["demo_mode"]
    assert not any(r["name"] == "trial" for r in client.get(path).json())


@override_settings(APP_AUTH_REQUIRED=False, DNS_DEFAULT_DEMO_MODE=True)
def test_anonymous_demo_cannot_enter_real_workspace():
    client = APIClient()
    assert client.post("/api/auth/mode", {"demo_mode": False}, format="json").status_code == 403
    assert client.get("/api/auth/me").json()["demo_mode"]
    assert client.get("/api/accounts").json()[0]["id"] == "demo"
