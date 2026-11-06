from __future__ import annotations

from .base import DNSProviderAdapter
from .godaddy import GoDaddyAdapter
from .cloudflare import CloudflareAdapter
from .aliyun import AliyunAdapter
from .tencent import TencentAdapter


class UnsupportedProviderError(ValueError):
    pass


class ProviderFactory:
    def __init__(self, repository, demo_mode: bool = False):
        self.repository = repository
        self.demo_mode = demo_mode
        self._demo_adapters = {}

    def for_account(self, account) -> DNSProviderAdapter:
        if account.provider == "godaddy":
            credentials = self.repository.decrypt(account)
            demo_account = self.demo_mode and credentials.get("token") == "demo-token"
            if demo_account and str(account.id) in self._demo_adapters:
                return self._demo_adapters[str(account.id)]
            adapter = GoDaddyAdapter(
                account,
                credentials,
                demo_mode=demo_account,
            )
            if demo_account:
                self._demo_adapters[str(account.id)] = adapter
            return adapter
        adapters = {"cloudflare": CloudflareAdapter, "aliyun": AliyunAdapter, "tencent": TencentAdapter}
        if account.provider in adapters:
            return adapters[account.provider](account, self.repository.decrypt(account))
        raise UnsupportedProviderError(
            f"Provider '{account.provider}' is not supported"
        )
