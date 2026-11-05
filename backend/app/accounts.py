from __future__ import annotations

from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


ProviderName = Literal["godaddy", "cloudflare", "aliyun", "tencent"]
AccountStatus = Literal["unknown", "active", "error", "disabled"]


class AccountCredential(BaseModel):
    provider: ProviderName
    values: Dict[str, str] = Field(min_length=1)

    @field_validator("values")
    @classmethod
    def values_must_be_nonempty(cls, values: Dict[str, str]) -> Dict[str, str]:
        if any(not key.strip() or not value.strip() for key, value in values.items()):
            raise ValueError("credential keys and values must not be blank")
        return values

    @model_validator(mode="after")
    def provider_fields_are_present(self):
        required = {
            "godaddy": ("token",),
            "cloudflare": ("token",),
            "aliyun": ("access_key_id", "access_key_secret"),
            "tencent": ("secret_id", "secret_key"),
        }[self.provider]
        missing = [field for field in required if not self.values.get(field, "").strip()]
        if missing:
            raise ValueError(f"{self.provider} requires credentials: {', '.join(missing)}")
        self.values = {key: value.strip() for key, value in self.values.items()}
        return self


class ProviderAccountSummary(BaseModel):
    id: str
    provider: ProviderName
    display_name: str
    status: AccountStatus
    is_default: bool
    zone_count: int = Field(default=0, ge=0)
    last_verified_at: Optional[str] = None
    last_error: Optional[str] = None
