from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.providers.aliyun import AliyunAdapter
from backend.providers.cloudflare import CloudflareAdapter
from backend.providers.factory import ProviderFactory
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
    repository.decrypt.assert_called_once_with(account)
