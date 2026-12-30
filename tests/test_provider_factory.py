import gc
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from backend.providers.aliyun import AliyunAdapter
from backend.providers.cloudflare import CloudflareAdapter
from backend.providers.factory import ProviderFactory
from backend.providers.godaddy import GoDaddyAdapter
from backend.providers.tencent import TencentAdapter


@pytest.mark.parametrize(("provider", "credentials", "adapter_class"), [
    ("cloudflare", {"token": "test-token"}, CloudflareAdapter),
    ("aliyun", {"access_key_id": "test-id", "access_key_secret": "test-secret"}, AliyunAdapter),
    ("tencent", {"secret_id": "test-id", "secret_key": "test-key"}, TencentAdapter),
])
def test_factory_builds_real_provider_adapter_even_when_godaddy_demo_is_enabled(provider, credentials, adapter_class):
    account = SimpleNamespace(id="account-1", provider=provider, api_base="")
    repository = Mock()
    repository.decrypt.return_value = credentials

    adapter = ProviderFactory(repository, demo_mode=True).for_account(account)

    assert isinstance(adapter, adapter_class)
    assert adapter.capabilities().implemented is True
    if provider == "cloudflare":
        assert adapter.token_provider is None
    repository.decrypt.assert_called_once_with(account)


def test_factory_uses_live_godaddy_for_real_credentials_when_global_demo_mode_is_enabled():
    account = SimpleNamespace(id="account-1", provider="godaddy", api_base="https://api.godaddy.com")
    repository = Mock()
    repository.decrypt.return_value = {"token": "real-pat"}

    adapter = ProviderFactory(repository, demo_mode=True).for_account(account)

    assert isinstance(adapter, GoDaddyAdapter)
    assert adapter.demo_mode is False
    repository.decrypt.assert_called_once_with(account)


def test_factory_uses_refreshing_access_token_for_cloudflare_oauth_credentials():
    account = SimpleNamespace(id="account-1", pk="account-1", provider="cloudflare", api_base="")
    repository = Mock()
    repository.decrypt.return_value = {"auth_mode": "oauth", "token": "access-token", "refresh_token": "refresh-token"}

    adapter = ProviderFactory(repository).for_account(account)

    assert isinstance(adapter, CloudflareAdapter)
    assert adapter.token_provider is not None


def test_factory_reuses_adapter_and_invalidates_it_after_credentials_change():
    account = SimpleNamespace(id="account-1", provider="cloudflare", api_base="")
    repository = Mock()
    repository.decrypt.return_value = {"token": "test-token"}
    factory = ProviderFactory(repository)

    first = factory.for_account(account)
    second = factory.for_account(account)

    assert first is second
    repository.decrypt.assert_called_once_with(account)

    factory.invalidate(account.id)
    third = factory.for_account(account)

    assert third is not first
    assert repository.decrypt.call_count == 2


def test_changed_credential_or_endpoint_replaces_cached_client_without_local_invalidation():
    repository = Mock()
    repository.decrypt.side_effect = lambda account: {"token": f"mock-{account.credential_ciphertext}"}
    factory = ProviderFactory(repository)
    account = SimpleNamespace(id="a", provider="cloudflare", api_base="", credential_ciphertext="v1")
    original = factory.for_account(account)

    account.credential_ciphertext = "v2"
    rotated = factory.for_account(account)
    assert rotated is not original
    assert rotated.token == "mock-v2"
    account.api_base = "https://new.example.org"
    assert factory.for_account(account).api_base == "https://new.example.org/client/v4"


def test_invalidation_during_construction_cannot_publish_an_old_adapter():
    started, resume = Event(), Event()
    account = SimpleNamespace(id="a", provider="cloudflare", api_base="")
    repository = Mock()

    def decrypt(_):
        started.set()
        assert resume.wait(5)
        return {"token": "old"}

    repository.decrypt.side_effect = decrypt
    factory = ProviderFactory(repository)
    with ThreadPoolExecutor(max_workers=1) as executor:
        old = executor.submit(factory.for_account, account)
        assert started.wait(5)
        factory.invalidate(account.id)
        resume.set()
        with pytest.raises(ValueError, match="账号信息已变更"):
            old.result(timeout=5)

    repository.decrypt.side_effect = None
    repository.decrypt.return_value = {"token": "new"}
    assert factory.for_account(account).token == "new"


def test_current_snapshot_waiting_for_a_stale_one_gets_a_client_on_the_first_try():
    checking_old, waiting = Event(), Event()
    old = SimpleNamespace(id="a", provider="cloudflare", api_base="", credential_ciphertext="v1")
    current = SimpleNamespace(id="a", provider="cloudflare", api_base="", credential_ciphertext="v2")

    class ObservedCache(dict):
        def get(self, key, default=None):
            # 在新请求取得旧槽、等待旧快照校验完成时，才允许旧请求清理缓存。
            if checking_old.is_set():
                waiting.set()
            return super().get(key, default)

    def matches_connection(account):
        if account is old:
            checking_old.set()
            assert waiting.wait(5)
            return False
        return True

    repository = Mock()
    repository.matches_connection.side_effect = matches_connection
    repository.decrypt.return_value = {"token": "current"}
    factory = ProviderFactory(repository)
    factory._adapters = ObservedCache()
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(factory.for_account, old)
        assert checking_old.wait(5)
        second = executor.submit(factory.for_account, current)
        with pytest.raises(ValueError, match="账号信息已变更"):
            first.result(timeout=10)
        assert second.result(timeout=10) is factory.for_account(current)
    repository.decrypt.assert_called_once_with(current)


def test_invalidating_during_pagination_allows_in_flight_reads_to_finish(monkeypatch):
    account = SimpleNamespace(id="a", provider="cloudflare", api_base="")
    factory = ProviderFactory(Mock(decrypt=Mock(return_value={"token": "mock-token"})))

    def respond(request):
        if request.url.path.endswith("/zones"):
            factory.invalidate(account.id)
            result = [{"id": "one", "name": "example.org"}]
        else:
            result = [{"id": "record"}]
        return httpx.Response(200, json={"success": True, "result": result})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    close = Mock(wraps=client.close)
    monkeypatch.setattr(client, "close", close)
    monkeypatch.setattr("backend.providers.cloudflare.httpx.Client", lambda **kwargs: client)
    adapter = factory.for_account(account)
    assert adapter.list_zones()[0].record_count == 1
    close.assert_not_called()
    del adapter
    gc.collect()
    close.assert_called_once_with()
    assert client.is_closed


def test_godaddy_eviction_closes_the_nested_http_client():
    account = SimpleNamespace(id="a", provider="godaddy", api_base="")
    factory = ProviderFactory(Mock(decrypt=Mock(return_value={"token": "mock-token"})))
    client = factory.for_account(account).client.http
    factory.invalidate(account.id)
    gc.collect()
    assert client.is_closed


@pytest.mark.parametrize("payload", [
    {"expires_in": 3600},
    {"access_token": "access-token"},
    {"access_token": None, "expires_in": 3600},
    {"access_token": "", "expires_in": 3600},
    {"access_token": "   ", "expires_in": 3600},
    {"access_token": "access-token", "expires_in": 0},
    {"access_token": "access-token", "expires_in": -1},
])
def test_factory_rejects_incomplete_cloudflare_oauth_refresh_payload(monkeypatch, payload):
    account = SimpleNamespace(pk="account-1", provider="cloudflare")
    current_account = SimpleNamespace(pk="account-1")
    repository = Mock()
    repository.decrypt.return_value = {
        "auth_mode": "oauth",
        "token": "expired-token",
        "refresh_token": "refresh-token",
        "expires_at": "0",
    }
    response = Mock()
    response.json.return_value = payload
    monkeypatch.setattr("backend.providers.factory.ProviderAccount.objects.get", lambda **kwargs: current_account)
    monkeypatch.setattr("backend.providers.factory.httpx.post", lambda *args, **kwargs: response)
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")

    with pytest.raises(ValueError, match="Cloudflare authorization refresh failed"):
        ProviderFactory(repository)._cloudflare_access_token(account)

    repository.replace_credentials.assert_not_called()


@pytest.mark.parametrize("rotated_refresh_token", [None, "", "   ", 123])
def test_factory_preserves_current_cloudflare_refresh_token_when_rotation_is_invalid(monkeypatch, rotated_refresh_token):
    account = SimpleNamespace(pk="account-1", provider="cloudflare")
    current_account = SimpleNamespace(pk="account-1")
    repository = Mock()
    repository.decrypt.return_value = {
        "auth_mode": "oauth",
        "token": "expired-token",
        "refresh_token": "current-refresh-token",
        "expires_at": "0",
    }
    response = Mock()
    response.json.return_value = {
        "access_token": "new-access-token",
        "refresh_token": rotated_refresh_token,
        "expires_in": 3600,
    }
    monkeypatch.setattr("backend.providers.factory.ProviderAccount.objects.get", lambda **kwargs: current_account)
    monkeypatch.setattr("backend.providers.factory.httpx.post", lambda *args, **kwargs: response)
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "client-secret")

    access_token = ProviderFactory(repository)._cloudflare_access_token(account)

    assert access_token == "new-access-token"
    updated = repository.replace_credentials.call_args.args[1]
    assert updated["refresh_token"] == "current-refresh-token"


def test_factory_keeps_synthetic_godaddy_credentials_in_demo_mode():
    account = SimpleNamespace(id="demo-account", provider="godaddy", api_base="https://api.godaddy.com")
    repository = Mock()
    repository.decrypt.return_value = {"token": "demo-token"}

    adapter = ProviderFactory(repository, demo_mode=True).for_account(account)

    assert isinstance(adapter, GoDaddyAdapter)
    assert adapter.demo_mode is True
    assert [zone.name for zone in adapter.list_zones()] == ["example.com", "api-service.com", "shiyi.dev"]
