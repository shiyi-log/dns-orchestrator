from __future__ import annotations

import os
import threading
import time
import weakref
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator

import httpx

from backend.accounts.models import ProviderAccount
from .base import DNSProviderAdapter
from .godaddy import GoDaddyAdapter
from .cloudflare import CloudflareAdapter
from .aliyun import AliyunAdapter
from .tencent import TencentAdapter


class UnsupportedProviderError(ValueError):
    pass


class AccountUnavailableError(ValueError):
    """The selected account has changed or no longer exists."""


@dataclass(repr=False)
class _AdapterSlot:
    version: tuple[str, str, str | None] | None = None
    adapter: DNSProviderAdapter | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


class ProviderFactory:
    def __init__(self, repository, demo_mode: bool = False):
        self.repository = repository
        self.demo_mode = demo_mode
        self._adapters: dict[str, _AdapterSlot] = {}
        self._adapters_guard = threading.Lock()
        self._refresh_locks = {}
        self._refresh_locks_guard = threading.Lock()

    @contextmanager
    def _locked_slot(self, account_id: str) -> Iterator[_AdapterSlot]:
        while True:
            with self._adapters_guard:
                slot = self._adapters.get(account_id)
                if slot is None:
                    slot = self._adapters[account_id] = _AdapterSlot()
            with slot.lock:
                # 等锁时旧快照可能已移除了空槽。此处尚未构造客户端或发出请求。
                with self._adapters_guard:
                    if self._adapters.get(account_id) is not slot:
                        continue
                yield slot
                return

    def for_account(self, account) -> DNSProviderAdapter:
        account_id = str(account.id)
        version = (account.provider, account.api_base, getattr(account, "credential_ciphertext", None))
        with self._locked_slot(account_id) as slot:
            # 其他进程可能已修改或删除账号，即使命中缓存也要检查当前快照。
            if not self.repository.matches_connection(account):
                # 迟到的旧快照不能淘汰已换新的连接池。
                if slot.adapter is None or slot.version == version:
                    with self._adapters_guard:
                        if self._adapters.get(account_id) is slot:
                            del self._adapters[account_id]
                raise AccountUnavailableError("账号信息已变更，请重试")
            if slot.adapter is None or slot.version != version:
                slot.adapter = self._build_adapter(account)
                slot.version = version
            with self._adapters_guard:
                if self._adapters.get(account_id) is not slot:
                    raise AccountUnavailableError("账号信息已变更，请重试")
                return slot.adapter

    def _build_adapter(self, account) -> DNSProviderAdapter:
        if account.provider == "godaddy":
            credentials = self.repository.decrypt(account)
            demo_account = self.demo_mode and credentials.get("token") == "demo-token"
            adapter = GoDaddyAdapter(
                account,
                credentials,
                demo_mode=demo_account,
            )
            client = adapter.client.http
        elif account.provider == "cloudflare":
            credentials = self.repository.decrypt(account)
            if credentials.get("auth_mode") != "oauth":
                adapter = CloudflareAdapter(account, credentials)
            else:
                adapter = CloudflareAdapter(
                    account,
                    credentials,
                    token_provider=lambda: self._cloudflare_access_token(account),
                )
            client = adapter.http
        else:
            adapters = {"aliyun": AliyunAdapter, "tencent": TencentAdapter}
            if account.provider not in adapters:
                raise UnsupportedProviderError(
                    f"Provider '{account.provider}' is not supported"
                )
            adapter = adapters[account.provider](account, self.repository.decrypt(account))
            client = adapter.http if account.provider == "aliyun" else adapter.client

        # 正在分页或并发统计的请求仍持有适配器，最后一个引用释放后再关闭连接池。
        # 回调只绑定 HTTP 客户端，避免反向持有适配器本身。
        weakref.finalize(adapter, client.close)
        return adapter

    def invalidate(self, account_id: str) -> None:
        with self._adapters_guard:
            self._adapters.pop(str(account_id), None)

    def _cloudflare_access_token(self, account) -> str:
        lock = self._refresh_lock(str(account.pk))
        with lock:
            current_account = ProviderAccount.objects.get(pk=account.pk)
            credentials = self.repository.decrypt(current_account)
            expires_at = float(credentials.get("expires_at", "0"))
            if expires_at > time.time() + 60:
                return credentials["token"]

            refresh_token = credentials.get("refresh_token", "")
            client_id = os.environ.get("CLOUDFLARE_OAUTH_CLIENT_ID", "").strip()
            client_secret = os.environ.get("CLOUDFLARE_OAUTH_CLIENT_SECRET", "").strip()
            if not refresh_token or not client_id or not client_secret:
                raise ValueError("Cloudflare authorization expired; reconnect the account")

            try:
                response = httpx.post(
                    "https://dash.cloudflare.com/oauth2/token",
                    data={"grant_type": "refresh_token", "refresh_token": refresh_token},
                    auth=httpx.BasicAuth(client_id, client_secret),
                    timeout=15,
                )
                response.raise_for_status()
                payload = response.json()
            except (httpx.HTTPError, ValueError):
                raise ValueError("Cloudflare authorization refresh failed; reconnect the account") from None
            try:
                expires_in = int(payload["expires_in"])
                token = payload["access_token"]
                if isinstance(payload["expires_in"], bool) or expires_in <= 0:
                    raise ValueError
                if not isinstance(token, str) or not token.strip():
                    raise ValueError
                token = token.strip()
            except (ValueError, KeyError, TypeError):
                raise ValueError("Cloudflare authorization refresh failed; reconnect the account") from None

            rotated_refresh_token = payload.get("refresh_token")
            if not isinstance(rotated_refresh_token, str) or not rotated_refresh_token.strip():
                rotated_refresh_token = refresh_token
            updated = {**credentials, "token": str(token), "expires_at": str(int(time.time()) + expires_in)}
            updated["refresh_token"] = rotated_refresh_token.strip()
            self.repository.replace_credentials(current_account, updated)
            return updated["token"]

    def _refresh_lock(self, account_id: str) -> threading.Lock:
        with self._refresh_locks_guard:
            return self._refresh_locks.setdefault(account_id, threading.Lock())
