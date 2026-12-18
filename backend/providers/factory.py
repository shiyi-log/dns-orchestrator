from __future__ import annotations

import os
import threading
import time
import httpx
from backend.accounts.models import ProviderAccount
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
        self._refresh_locks = {}
        self._refresh_locks_guard = threading.Lock()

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
        if account.provider == "cloudflare":
            credentials = self.repository.decrypt(account)
            if credentials.get("auth_mode") != "oauth":
                return CloudflareAdapter(account, credentials)
            return CloudflareAdapter(
                account,
                credentials,
                token_provider=lambda: self._cloudflare_access_token(account),
            )
        adapters = {"aliyun": AliyunAdapter, "tencent": TencentAdapter}
        if account.provider in adapters:
            return adapters[account.provider](account, self.repository.decrypt(account))
        raise UnsupportedProviderError(
            f"Provider '{account.provider}' is not supported"
        )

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
