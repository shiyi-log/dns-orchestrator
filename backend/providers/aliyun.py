from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import quote

import httpx

from .base import DNSProviderAdapter, DNSRecord, DNSRecordDraft, ProviderCapabilities, ProviderStatus, Zone
from .errors import ProviderAPIError


class AliyunAPIError(ProviderAPIError):
    """An AliDNS error using the application's provider-error contract."""


class AliyunAdapter(DNSProviderAdapter):
    """Alibaba Cloud public DNS RPC API, version 2015-01-09.

    Requests use signed POST forms, so access keys and DNS values do not appear
    in request URLs. Only read actions are retried; writes are never replayed.
    """

    provider = "aliyun"
    record_types = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA")

    def __init__(
        self,
        account: Any,
        credential_values: dict[str, str],
        http_client: Optional[httpx.Client] = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Optional[Callable[[], datetime]] = None,
        nonce_factory: Optional[Callable[[], str]] = None,
    ):
        for field in ("access_key_id", "access_key_secret"):
            if not credential_values.get(field, "").strip():
                raise ValueError(f"Aliyun DNS requires {field}")
        self.credentials = credential_values
        self.api_base = (getattr(account, "api_base", "") or "https://alidns.aliyuncs.com").rstrip("/") + "/"
        self.http = http_client or httpx.Client(timeout=15)
        self.sleeper = sleeper
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.nonce_factory = nonce_factory or (lambda: str(uuid.uuid4()))

    def verify_connection(self) -> ProviderStatus:
        try:
            return ProviderStatus(provider=self.provider, status="active", zone_count=len(self.list_zones()))
        except (AliyunAPIError, ValueError) as exc:
            return ProviderStatus(provider=self.provider, status="error", error=str(exc))

    def list_zones(self) -> list[Zone]:
        return [
            self._normalize_zone(item)
            for item in self._pages("DescribeDomains", "Domains", "Domain")
            if item.get("DomainName")
        ]

    def list_records(self, zone: Zone) -> list[DNSRecord]:
        return [
            self._normalize_record(zone, item)
            for item in self._pages("DescribeDomainRecords", "DomainRecords", "Record", DomainName=zone.name)
            if item.get("Type") in self.record_types
        ]

    def create_record(self, zone: Zone, draft: DNSRecordDraft) -> DNSRecord:
        values = self._draft_payload(zone, draft)
        payload = self._call("AddDomainRecord", DomainName=zone.name, **values)
        if not payload.get("RecordId"):
            raise AliyunAPIError(502, "Aliyun DNS did not return a record ID")
        return self._normalize_record(zone, {
            **values, "RecordId": str(payload["RecordId"]), "Status": "ENABLE",
        })

    def update_record(self, zone: Zone, record_id: str, draft: DNSRecordDraft) -> DNSRecord:
        # AliDNS mutations accept only RecordId, without a DomainName boundary.
        # Check ownership before allowing a record ID from another zone to act.
        current = self._owned_record(zone, record_id)
        values = self._draft_payload(zone, draft, current.get("Line", "default"))
        self._call("UpdateDomainRecord", RecordId=record_id, **values)
        return self._normalize_record(zone, {**current, **values, "RecordId": record_id})

    def delete_record(self, zone: Zone, record_id: str) -> None:
        self._owned_record(zone, record_id)
        self._call("DeleteDomainRecord", RecordId=record_id)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.provider, implemented=True, record_types=list(self.record_types),
            fields=["name", "content", "ttl", "priority", "line"],
        )

    def _owned_record(self, zone: Zone, record_id: str) -> dict[str, Any]:
        payload = self._call("DescribeDomainRecordInfo", RecordId=record_id)
        if str(payload.get("DomainName", "")).rstrip(".").lower() != zone.name.rstrip(".").lower():
            raise AliyunAPIError(404, "DNS record was not found in the requested zone")
        return payload

    def _draft_payload(self, zone: Zone, draft: DNSRecordDraft, default_line: str = "default") -> dict[str, Any]:
        if draft.type not in self.record_types:
            raise ValueError(f"Aliyun DNS does not support record type {draft.type}")
        if draft.ttl < 60:
            raise ValueError("Aliyun DNS TTL must be at least 60 seconds")
        line = draft.provider_fields.get("line", default_line)
        if not isinstance(line, str) or not line.strip():
            raise ValueError("Aliyun DNS resolution line must not be blank")
        name = draft.name.rstrip(".")
        suffix = "." + zone.name.rstrip(".")
        if name.lower() == zone.name.rstrip(".").lower():
            name = "@"
        elif name.lower().endswith(suffix.lower()):
            name = name[:-len(suffix)]
        values: dict[str, Any] = {
            "RR": name or "@", "Type": draft.type, "Value": draft.content,
            "TTL": draft.ttl, "Line": line,
        }
        if draft.type == "MX":
            priority = draft.priority if draft.priority is not None else 10
            if not 1 <= priority <= 50:
                raise ValueError("Aliyun DNS MX priority must be between 1 and 50")
            values["Priority"] = priority
        return values

    @staticmethod
    def _normalize_zone(item: dict[str, Any]) -> Zone:
        try:
            return Zone(
                id=str(item.get("DomainId") or item["DomainName"]),
                name=item["DomainName"],
                record_count=int(item.get("RecordCount") or 0),
                provider_fields={"punycode": item.get("PunyCode", item["DomainName"])},
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AliyunAPIError(502, "Aliyun DNS returned an invalid domain response") from exc

    @staticmethod
    def _normalize_record(zone: Zone, item: dict[str, Any]) -> DNSRecord:
        try:
            if not item.get("RecordId") or item.get("Value") is None or int(item["TTL"]) < 60:
                raise ValueError("Missing or invalid record fields")
            return DNSRecord(
                id=str(item["RecordId"]), zone=zone.name, type=item["Type"],
                name=item.get("RR") or "@", content=str(item["Value"]), ttl=int(item["TTL"]),
                priority=int(item["Priority"]) if item["Type"] == "MX" and item.get("Priority") is not None else None,
                status="disabled" if str(item.get("Status", "ENABLE")).upper() == "DISABLE" else "active",
                provider_fields={"line": item.get("Line", "default"), "locked": bool(item.get("Locked", False))},
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AliyunAPIError(502, "Aliyun DNS returned an invalid record response") from exc

    def _pages(self, action: str, container: str, key: str, **values: Any):
        page, count = 1, 0
        while True:
            payload = self._call(action, PageNumber=page, PageSize=100, **values)
            group = payload.get(container)
            items = group.get(key) if isinstance(group, dict) else None
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise AliyunAPIError(502, "Aliyun DNS returned an invalid list response")
            try:
                total = int(payload.get("TotalCount", count + len(items)))
                if total < 0:
                    raise ValueError("Invalid total count")
            except (TypeError, ValueError) as exc:
                raise AliyunAPIError(502, "Aliyun DNS returned an invalid pagination response") from exc
            yield from items
            count += len(items)
            if not items or count >= total:
                return
            page += 1

    def _signed_values(self, action: str, values: dict[str, Any]) -> dict[str, str]:
        params = {
            "Action": action, "Version": "2015-01-09", "Format": "JSON",
            "AccessKeyId": self.credentials["access_key_id"],
            "SignatureMethod": "HMAC-SHA1", "SignatureVersion": "1.0",
            "SignatureNonce": self.nonce_factory(),
            "Timestamp": self.clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            **{key: str(value) for key, value in values.items() if value is not None},
        }
        encoded = "&".join(quote(key, safe="~") + "=" + quote(value, safe="~") for key, value in sorted(params.items()))
        string_to_sign = "POST&%2F&" + quote(encoded, safe="~")
        digest = hmac.new(
            (self.credentials["access_key_secret"] + "&").encode(),
            string_to_sign.encode(), hashlib.sha1,
        ).digest()
        params["Signature"] = base64.b64encode(digest).decode()
        return params

    def _call(self, action: str, **values: Any) -> dict[str, Any]:
        attempts = 2 if action.startswith("Describe") else 1
        for attempt in range(attempts):
            try:
                response = self.http.post(self.api_base, data=self._signed_values(action, values))
            except httpx.RequestError as exc:
                if attempt + 1 < attempts:
                    self.sleeper(0.05)
                    continue
                raise AliyunAPIError(503, "Aliyun DNS request could not reach the service", retryable=True) from exc
            retryable = response.status_code in {429, 500, 502, 503, 504}
            if retryable and attempt + 1 < attempts:
                self.sleeper(0.05)
                continue
            try:
                payload = response.json()
            except ValueError as exc:
                raise AliyunAPIError(
                    response.status_code if response.is_error else 502,
                    "Aliyun DNS returned an invalid JSON response", retryable=retryable,
                ) from exc
            if not isinstance(payload, dict):
                raise AliyunAPIError(502, "Aliyun DNS returned an invalid response")
            code = str(payload.get("Code", ""))
            retryable = retryable or code.startswith(("Throttling", "ServiceUnavailable", "InternalError"))
            if retryable and attempt + 1 < attempts:
                self.sleeper(0.05)
                continue
            if response.is_error or code:
                status = response.status_code if response.is_error else 400
                if code.startswith("Throttling"):
                    status = 429
                elif code.startswith("Forbidden"):
                    status = 403
                elif code.startswith(("InvalidAccessKeyId", "SignatureDoesNotMatch")):
                    status = 401
                elif code.startswith(("DomainNotExist", "InvalidDomainName.NoExist", "DomainRecordNotExist", "InvalidRecordId.NotFound")):
                    status = 404
                elif retryable and status < 500:
                    status = 503
                message = str(payload.get("Message") or code or f"HTTP {status}")
                for secret in self.credentials.values():
                    if secret:
                        message = message.replace(secret, "[redacted]")
                raise AliyunAPIError(status, f"Aliyun DNS: {message}", retryable=retryable)
            return payload
        raise AliyunAPIError(503, "Aliyun DNS request failed", retryable=True)
