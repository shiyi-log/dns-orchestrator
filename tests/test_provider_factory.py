from types import SimpleNamespace
from unittest.mock import Mock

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
