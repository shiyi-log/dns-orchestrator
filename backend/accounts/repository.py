from __future__ import annotations

import json
from typing import Optional

from django.db import transaction

from backend.app.accounts import AccountCredential
from backend.app.crypto import decrypt_secret, encrypt_secret

from .models import ProviderAccount, Workspace


DEFAULT_API_BASES = {
    "godaddy": "https://api.godaddy.com",
    "cloudflare": "https://api.cloudflare.com",
    "aliyun": "https://alidns.aliyuncs.com",
    "tencent": "https://dnspod.tencentcloudapi.com",
}


class ProviderAccountRepository:
    def __init__(self, encryption_key: str):
        self.encryption_key = encryption_key

    def list(self, workspace: Workspace):
        return list(
            ProviderAccount.objects.filter(workspace=workspace)
            .order_by("-is_default", "display_name", "created_at")
        )

    def create(
        self,
        workspace: Workspace,
        provider: str,
        display_name: str,
        credential: AccountCredential,
        api_base: Optional[str] = None,
    ) -> ProviderAccount:
        has_accounts = ProviderAccount.objects.filter(workspace=workspace).exists()
        return ProviderAccount.objects.create(
            workspace=workspace,
            provider=provider,
            display_name=display_name.strip(),
            api_base=api_base or DEFAULT_API_BASES.get(provider, ""),
            credential_ciphertext=encrypt_secret(
                json.dumps(credential.values, sort_keys=True),
                self.encryption_key,
            ),
            is_default=not has_accounts,
        )

    def decrypt(self, account: ProviderAccount) -> dict[str, str]:
        return json.loads(decrypt_secret(account.credential_ciphertext, self.encryption_key))

    def matches_connection(self, account: ProviderAccount) -> bool:
        """只在新建连接池时确认账号仍存在，且连接配置与读出的快照相同。"""
        return ProviderAccount.objects.filter(
            pk=account.pk,
            workspace_id=account.workspace_id,
            provider=account.provider,
            api_base=account.api_base,
            credential_ciphertext=account.credential_ciphertext,
        ).exists()

    def replace_credentials(self, account: ProviderAccount, values: dict[str, str]) -> None:
        account.credential_ciphertext = encrypt_secret(
            json.dumps(values, sort_keys=True),
            self.encryption_key,
        )
        account.save(update_fields=["credential_ciphertext", "updated_at"])

    @transaction.atomic
    def set_default(self, account: ProviderAccount) -> ProviderAccount:
        ProviderAccount.objects.filter(workspace=account.workspace).update(is_default=False)
        ProviderAccount.objects.filter(pk=account.pk).update(is_default=True)
        return ProviderAccount.objects.get(pk=account.pk)

    def delete(self, account_id):
        ProviderAccount.objects.filter(pk=account_id).delete()
