import os
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")

import django

django.setup()

import pytest
import httpx
from rest_framework.test import APIClient

from backend.app.config import Settings
from backend.app.accounts import AccountCredential
from backend.accounts.models import ProviderAccount
from backend.dns_api import services as services_module
from backend.providers.base import ProviderStatus


pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def account_routes(settings, monkeypatch):
    # 使用账号接口测试提供商适配器，演示工作区另有独立路由和用例。
    settings.DNS_DEFAULT_DEMO_MODE = False
    monkeypatch.setattr(services_module, "account_service", services_module.account_service)


def account_client():
    services_module.configure_account_service(Settings(godaddy_demo_mode=True))
    return APIClient()


def create_account(client, name):
    response = client.post(
        "/api/accounts",
        {
            "provider": "godaddy",
            "display_name": name,
            "credential": {"token": "demo-token"},
        },
        format="json",
    )
    assert response.status_code == 201
    return response.json()


def test_provider_metadata_marks_all_adapters_supported():
    client = account_client()

    response = client.get("/api/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}
    assert providers["godaddy"]["implemented"] is True
    assert set(providers) == {"godaddy", "cloudflare", "aliyun", "tencent"}
    assert all(item["implemented"] for item in providers.values())
    assert providers["cloudflare"]["optional_credential_fields"] == ["account_id"]


def test_cloudflare_oauth_callback_checks_state_and_stores_tokens_encrypted(monkeypatch):
    client = account_client()
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr("backend.dns_api.views._frontend_origin", lambda request: "http://testserver")
    csrf = client.get("/api/csrf").json()["csrf_token"]
    started = client.post("/api/oauth/cloudflare/start", HTTP_X_CSRFTOKEN=csrf)

    assert started.status_code == 200
    query = parse_qs(urlparse(started.json()["authorization_url"]).query)
    assert query["client_id"] == ["client-id"]
    assert query["scope"] == ["dns.write zone.read offline_access"]
    assert query["redirect_uri"] == ["http://testserver/api/oauth/cloudflare/callback"]

    import httpx
    monkeypatch.setattr("backend.dns_api.views.httpx.post", lambda *args, **kwargs: httpx.Response(200, json={
        "access_token": "access-test",
        "refresh_token": "refresh-test",
        "expires_in": 3600,
        "scope": "dns.write zone.read offline_access",
    }, request=httpx.Request("POST", "https://dash.cloudflare.com/oauth2/token")))
    callback = client.get(f"/api/oauth/cloudflare/callback?code=auth-code&state={query['state'][0]}")

    account = ProviderAccount.objects.get(provider="cloudflare")
    credentials = services_module.account_service.repository.decrypt(account)
    assert callback.status_code == 302
    assert callback["Location"].startswith("http://testserver/?cloudflare_authorized=")
    assert credentials["token"] == "access-test"
    assert credentials["refresh_token"] == "refresh-test"
    assert account.credential_ciphertext != "access-test"


def test_cloudflare_oauth_callback_returns_to_frontend_when_callback_is_on_api_origin(monkeypatch):
    client = account_client()
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_REDIRECT_URI", "http://localhost:8000/api/oauth/cloudflare/callback")
    csrf = client.get("/api/csrf").json()["csrf_token"]
    started = client.post(
        "/api/oauth/cloudflare/start",
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_ORIGIN="http://localhost:5173",
    )
    query = parse_qs(urlparse(started.json()["authorization_url"]).query)
    assert query["redirect_uri"] == ["http://localhost:8000/api/oauth/cloudflare/callback"]
    monkeypatch.setattr("backend.dns_api.views.httpx.post", lambda *args, **kwargs: httpx.Response(200, json={
        "access_token": "access-test",
        "refresh_token": "refresh-test",
        "expires_in": 3600,
        "scope": "dns.write zone.read offline_access",
    }, request=httpx.Request("POST", "https://dash.cloudflare.com/oauth2/token")))

    callback = client.get(f"/api/oauth/cloudflare/callback?code=auth-code&state={query['state'][0]}")

    assert callback.status_code == 302
    assert callback["Location"].startswith("http://localhost:5173/?cloudflare_authorized=")


@pytest.mark.parametrize("invalid_fields", [
    {"access_token": None},
    {"access_token": ""},
    {"access_token": "   "},
    {"refresh_token": None},
    {"refresh_token": ""},
    {"expires_in": 0},
    {"expires_in": -1},
])
def test_cloudflare_oauth_callback_rejects_empty_tokens_and_invalid_expiry(monkeypatch, invalid_fields):
    client = account_client()
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    csrf = client.get("/api/csrf").json()["csrf_token"]
    started = client.post("/api/oauth/cloudflare/start", HTTP_X_CSRFTOKEN=csrf)
    query = parse_qs(urlparse(started.json()["authorization_url"]).query)
    payload = {
        "access_token": "access-test",
        "refresh_token": "refresh-test",
        "expires_in": 3600,
        "scope": "dns.write zone.read offline_access",
        **invalid_fields,
    }
    monkeypatch.setattr("backend.dns_api.views.httpx.post", lambda *args, **kwargs: httpx.Response(
        200,
        json=payload,
        request=httpx.Request("POST", "https://dash.cloudflare.com/oauth2/token"),
    ))

    callback = client.get(f"/api/oauth/cloudflare/callback?code=auth-code&state={query['state'][0]}")

    assert callback.status_code == 400
    assert not ProviderAccount.objects.filter(provider="cloudflare").exists()


def test_verifying_cloudflare_account_preserves_refreshed_oauth_credentials(monkeypatch):
    account_client()
    service = services_module.account_service
    summary = service.create_account(
        provider="cloudflare",
        display_name="Cloudflare OAuth",
        credential=AccountCredential(provider="cloudflare", values={
            "auth_mode": "oauth",
            "token": "expired-access-token",
            "refresh_token": "current-refresh-token",
            "expires_at": "0",
        }),
    )
    account = service._get_account(summary.id)
    adapter = service.factory.for_account(account)
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr("backend.providers.factory.httpx.post", lambda *args, **kwargs: httpx.Response(
        200,
        json={
            "access_token": "refreshed-access-token",
            "refresh_token": "rotated-refresh-token",
            "expires_in": 3600,
        },
        request=httpx.Request("POST", "https://dash.cloudflare.com/oauth2/token"),
    ))

    def verify_connection():
        assert adapter.token_provider() == "refreshed-access-token"
        return ProviderStatus(provider="cloudflare", status="active", zone_count=1)

    monkeypatch.setattr(adapter, "verify_connection", verify_connection)
    monkeypatch.setattr(service.factory, "for_account", lambda _: adapter)

    verified = service.verify(summary.id)

    stored = ProviderAccount.objects.get(pk=summary.id)
    credentials = service.repository.decrypt(stored)
    assert verified.status == "active"
    assert credentials["token"] == "refreshed-access-token"
    assert credentials["refresh_token"] == "rotated-refresh-token"
    assert int(credentials["expires_at"]) > 0


def test_cloudflare_oauth_callback_rejects_invalid_state(monkeypatch):
    client = account_client()
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    csrf = client.get("/api/csrf").json()["csrf_token"]
    client.post("/api/oauth/cloudflare/start", HTTP_X_CSRFTOKEN=csrf)

    callback = client.get("/api/oauth/cloudflare/callback?code=auth-code&state=wrong-state")

    assert callback.status_code == 400
    assert ProviderAccount.objects.filter(provider="cloudflare").count() == 0


def test_cloudflare_oauth_start_requires_csrf_token(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")
    client = APIClient(enforce_csrf_checks=True)

    response = client.post("/api/oauth/cloudflare/start")

    assert response.status_code == 403


def test_account_response_redacts_credentials_and_verification_updates_status():
    client = account_client()
    account = create_account(client, "生产 GoDaddy")

    assert "credential" not in account
    assert "credential_ciphertext" not in account
    verified = client.post(f"/api/accounts/{account['id']}/verify")

    assert verified.status_code == 200
    assert verified.json()["status"] == "active"
    assert verified.json()["zone_count"] >= 1


def test_renaming_account_preserves_credentials_and_replacing_them_resets_verification(django_assert_num_queries):
    client = account_client()
    account = create_account(client, "原名称")
    stored = ProviderAccount.objects.get(pk=account["id"])
    original_ciphertext = stored.credential_ciphertext
    factory = services_module.account_service.factory
    cached_adapter = factory.for_account(stored)

    renamed = client.patch(
        f"/api/accounts/{account['id']}", {"display_name": "新名称"}, format="json"
    )
    stored.refresh_from_db()

    assert renamed.status_code == 200
    assert renamed.json()["display_name"] == "新名称"
    assert stored.credential_ciphertext == original_ciphertext
    with django_assert_num_queries(1):
        assert factory.for_account(stored) is cached_adapter
    old_snapshot = ProviderAccount.objects.get(pk=stored.pk)

    replaced = client.patch(
        f"/api/accounts/{account['id']}",
        {"credential": {"token": "replacement-token"}},
        format="json",
    )
    stored.refresh_from_db()

    assert replaced.status_code == 200
    assert stored.credential_ciphertext != original_ciphertext
    assert stored.status == "unknown"
    assert "credential" not in replaced.json()
    refreshed_adapter = factory.for_account(stored)
    assert refreshed_adapter is not cached_adapter
    with pytest.raises(ValueError, match="账号信息已变更"):
        factory.for_account(old_snapshot)
    with django_assert_num_queries(1):
        assert factory.for_account(stored) is refreshed_adapter


@pytest.mark.parametrize("change", ["credentials", "endpoint", "delete"])
def test_cached_connection_rejects_stale_snapshot_after_external_change(change):
    client = account_client()
    account = create_account(client, "缓存中的账号")
    service = services_module.account_service
    snapshot = service._get_account(account["id"])
    cached = service.factory.for_account(snapshot)

    # 直接改数据库，模拟其他进程写入，本进程不会收到 invalidate。
    current = ProviderAccount.objects.get(pk=snapshot.pk)
    if change == "credentials":
        service.repository.replace_credentials(current, {"token": "updated-test-token"})
    elif change == "endpoint":
        current.api_base = "https://provider.example.invalid"
        current.save(update_fields=["api_base"])
    else:
        current.delete()

    with pytest.raises(ValueError, match="账号信息已变更"):
        service.factory.for_account(snapshot)
    if change != "delete":
        assert service.factory.for_account(current) is not cached


def test_legacy_domains_reports_a_stale_default_account(monkeypatch):
    client = account_client()
    account = create_account(client, "默认账号")
    service = services_module.account_service
    service.factory.for_account(service._get_account(account["id"]))
    monkeypatch.setattr(service.repository, "matches_connection", lambda account: False)

    response = client.get("/api/domains")

    assert response.status_code == 400
    assert response.json() == {"detail": "账号信息已变更，请重试"}


def test_legacy_domains_reports_a_deleted_default_account(monkeypatch):
    client = account_client()
    account = create_account(client, "已删除账号")
    service = services_module.account_service
    selected = service._get_account(account["id"])
    monkeypatch.setattr(service, "default_account", lambda: selected)
    service.repository.delete(selected.pk)

    response = client.get("/api/domains")

    assert response.status_code == 400
    assert response.json() == {"detail": "account was not found"}


def test_snapshot_loaded_before_account_deletion_cannot_repopulate_the_cache():
    client = account_client()
    account = create_account(client, "待删除")
    service = services_module.account_service
    snapshot = service._get_account(account["id"])
    assert client.delete(f"/api/accounts/{account['id']}").status_code == 204

    with pytest.raises(ValueError, match="账号信息已变更"):
        service.factory.for_account(snapshot)


def test_default_switch_and_account_scoped_records_are_isolated():
    client = account_client()
    first = create_account(client, "账号一")
    second = create_account(client, "账号二")

    default_response = client.post(f"/api/accounts/{second['id']}/set-default")
    created = client.post(
        f"/api/accounts/{first['id']}/zones/example.com/records",
        {"type": "A", "name": "isolated", "content": "192.0.2.44", "ttl": 600},
        format="json",
    )
    first_records = client.get(f"/api/accounts/{first['id']}/zones/example.com/records")
    second_records = client.get(f"/api/accounts/{second['id']}/zones/example.com/records")
    legacy_domains = client.get("/api/domains")

    assert default_response.status_code == 200
    assert created.status_code == 201
    assert any(item["name"] == "isolated" for item in first_records.json())
    assert all(item["name"] != "isolated" for item in second_records.json())
    assert legacy_domains.status_code == 200


@pytest.mark.parametrize(("provider", "credential"), [
    ("cloudflare", {"token": "test-token"}),
    ("aliyun", {"access_key_id": "test-id", "access_key_secret": "test-secret"}),
    ("tencent", {"secret_id": "test-id", "secret_key": "test-key"}),
])
def test_new_provider_accounts_can_be_saved_without_network_calls(provider, credential):
    client = account_client()

    response = client.post(
        "/api/accounts",
        {
            "provider": provider,
            "display_name": f"Test {provider}",
            "credential": credential,
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["provider"] == provider
    assert response.json()["status"] == "unknown"
    assert "credential" not in response.json()


@pytest.mark.parametrize(("provider", "credential"), [
    ("godaddy", {"wrong": "value"}),
    ("cloudflare", {"account_id": "account-id"}),
    ("aliyun", {"access_key_id": "test-id"}),
    ("tencent", {"secret_key": "test-key"}),
])
def test_missing_provider_credentials_are_rejected_before_account_is_saved(provider, credential):
    client = account_client()
    before = ProviderAccount.objects.count()

    response = client.post("/api/accounts", {
        "provider": provider, "display_name": "Invalid credentials", "credential": credential,
    }, format="json")

    assert response.status_code == 400
    assert ProviderAccount.objects.count() == before


def test_invalid_credential_error_does_not_echo_submitted_secret():
    client = account_client()

    response = client.post("/api/accounts", {
        "provider": "aliyun", "display_name": "Invalid", "credential": {"access_key_secret": "private-secret-value"},
    }, format="json")

    assert response.status_code == 400
    assert "private-secret-value" not in response.content.decode()


def test_invalid_account_record_payload_returns_client_error():
    client = account_client()
    account = create_account(client, "Validation")

    response = client.post(f"/api/accounts/{account['id']}/zones/example.com/records", {
        "type": "A", "name": "www", "content": "192.0.2.2", "ttl": 2,
    }, format="json")

    assert response.status_code == 400


def test_tencent_subminute_ttl_survives_api_validation(monkeypatch):
    from backend.providers.base import DNSRecord, DNSRecordDraft, Zone

    class Adapter:
        def list_zones(self):
            return [Zone(id="9", name="example.com")]

        def create_record(self, zone, draft):
            assert isinstance(draft, DNSRecordDraft)
            assert draft.ttl == 30
            return DNSRecord(id="101", zone=zone.name, **draft.model_dump())

    client = account_client()
    created = client.post("/api/accounts", {
        "provider": "tencent", "display_name": "Tencent TTL", "credential": {"secret_id": "id", "secret_key": "key"},
    }, format="json")
    account_id = created.json()["id"]
    service = services_module.account_service
    monkeypatch.setattr(service.factory, "for_account", lambda account: Adapter())

    response = client.post(f"/api/accounts/{account_id}/zones/example.com/records", {
        "type": "A", "name": "www", "content": "192.0.2.2", "ttl": 30,
    }, format="json")

    assert response.status_code == 201
    assert response.json()["ttl"] == 30


def test_cloudflare_account_http_flow_uses_real_adapter_with_mock_transport(monkeypatch):
    methods = []

    def handler(request):
        methods.append(request.method)
        assert request.headers["Authorization"] == "Bearer cloudflare-test-token"
        if request.url.path.endswith("/zones"):
            result = [{"id": "zone-1", "name": "example.org", "status": "active"}]
        elif request.method == "GET":
            result = [{"id": "r1", "type": "A", "name": "www.example.org", "content": "192.0.2.1", "ttl": 1, "proxied": True}]
        elif request.method == "DELETE":
            result = {"id": "r1"}
        else:
            import json
            payload = json.loads(request.content)
            assert payload["name"] == "www.example.org"
            assert payload["ttl"] == 1
            result = {"id": "r1", **payload, "proxied": True}
        return httpx.Response(200, json={"success": True, "result": result, "result_info": {"total_pages": 1}})

    transport_client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("backend.providers.cloudflare.httpx.Client", lambda **kwargs: transport_client)
    client = account_client()
    response = client.post("/api/accounts", {
        "provider": "cloudflare", "display_name": "Cloudflare test", "credential": {"token": "cloudflare-test-token"},
    }, format="json")
    assert response.status_code == 201
    account_id = response.json()["id"]
    verified = client.post(f"/api/accounts/{account_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["status"] == "active"
    assert verified.json()["zone_count"] == 1
    zones = client.get(f"/api/accounts/{account_id}/zones")
    assert zones.json()[0]["name"] == "example.org"
    base = f"/api/accounts/{account_id}/zones/example.org/records"
    records = client.get(base)
    assert records.json()[0]["provider_fields"]["proxied"] is True
    draft = {"type": "A", "name": "www", "content": "192.0.2.2", "ttl": 1, "provider_fields": {"proxied": True}}
    created = client.post(base, draft, format="json")
    assert created.status_code == 201
    assert created.json()["ttl"] == 1
    updated = client.put(f"{base}/r1", draft, format="json")
    assert updated.status_code == 200
    deleted = client.delete(f"{base}/r1")
    assert deleted.status_code == 204
    assert methods.count("POST") == methods.count("PATCH") == methods.count("DELETE") == 1


def test_cloudflare_permission_errors_keep_provider_http_status(monkeypatch):
    def handler(request):
        return httpx.Response(403, json={"success": False, "errors": [{"message": "Missing DNS Read permission"}]})

    transport_client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("backend.providers.cloudflare.httpx.Client", lambda **kwargs: transport_client)
    client = account_client()
    response = client.post("/api/accounts", {
        "provider": "cloudflare", "display_name": "Denied", "credential": {"token": "test-token"},
    }, format="json")
    account_id = response.json()["id"]

    zones = client.get(f"/api/accounts/{account_id}/zones")

    assert zones.status_code == 403
    assert zones.json()["retryable"] is False
    assert zones.json()["detail"] == "Missing DNS Read permission"
