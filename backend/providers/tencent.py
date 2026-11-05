from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
from pydantic import ValidationError

from .base import (
    DNSProviderAdapter,
    DNSRecord,
    DNSRecordDraft,
    ProviderCapabilities,
    ProviderStatus,
    Zone,
)
from .errors import ProviderAPIError


class TencentAdapter(DNSProviderAdapter):
    """DNSPod's Tencent Cloud API (2021-03-23), signed with TC3."""

    provider = "tencent"
    record_types = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA")
    page_size = 100

    def __init__(
        self,
        account: Any,
        credential_values: dict[str, str],
        *,
        http_client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ):
        self.account = account
        self.credential_values = credential_values
        self.secret_id = credential_values.get("secret_id", "")
        self.secret_key = credential_values.get("secret_key", "")
        if not self.secret_id or not self.secret_key:
            raise ValueError("腾讯云需要 SecretId 和 SecretKey")
        self.api_base = (account.api_base or "https://dnspod.tencentcloudapi.com").rstrip("/") + "/"
        self.client = http_client or httpx.Client(timeout=15.0)
        self.sleeper = sleeper
        self.clock = clock

    def verify_connection(self) -> ProviderStatus:
        try:
            zones = self.list_zones()
        except ProviderAPIError as exc:
            return ProviderStatus(provider=self.provider, status="error", error=str(exc))
        return ProviderStatus(provider=self.provider, status="active", zone_count=len(zones))

    def list_zones(self) -> list[Zone]:
        zones: list[Zone] = []
        offset = 0
        while True:
            data = self._request(
                "DescribeDomainList", {"Type": "ALL", "Offset": offset, "Limit": self.page_size}, read=True,
            )
            items = self._items(data, "DomainList")
            for item in items:
                try:
                    if not item.get("DomainId") or not item.get("Name"):
                        raise ValueError("missing domain identity")
                    zones.append(Zone(
                        id=str(item["DomainId"]),
                        name=item["Name"],
                        status="active" if str(item.get("Status", "ENABLE")).upper() == "ENABLE" else "pending",
                        record_count=item.get("RecordCount", 0),
                    ))
                except (TypeError, ValueError, ValidationError):
                    raise self._malformed() from None
            offset += len(items)
            total = data.get("DomainCountInfo", {}).get("DomainTotal") if isinstance(data.get("DomainCountInfo"), dict) else None
            if self._last_page(items, offset, total):
                return zones

    def list_records(self, zone: Zone) -> list[DNSRecord]:
        records: list[DNSRecord] = []
        offset = 0
        while True:
            data = self._request("DescribeRecordList", {
                "Domain": zone.name, "Offset": offset, "Limit": self.page_size, "ErrorOnEmpty": "no",
            }, read=True)
            items = self._items(data, "RecordList")
            records.extend(self._normalize_record(zone, item) for item in items)
            offset += len(items)
            total = data.get("RecordCountInfo", {}).get("TotalCount") if isinstance(data.get("RecordCountInfo"), dict) else None
            if self._last_page(items, offset, total):
                return records

    def create_record(self, zone: Zone, draft: DNSRecordDraft) -> DNSRecord:
        payload = self._write_payload(zone, draft)
        data = self._request("CreateRecord", payload)
        return self._written_record(zone, payload, data)

    def update_record(self, zone: Zone, record_id: str, draft: DNSRecordDraft) -> DNSRecord:
        self._validate_draft(draft)
        numeric_id = self._record_id(record_id)
        data = self._request("DescribeRecord", {"Domain": zone.name, "RecordId": numeric_id}, read=True)
        info = data.get("RecordInfo")
        if not isinstance(info, dict):
            raise self._malformed()
        current = self._normalize_record(zone, info)
        payload = self._write_payload(zone, draft, current.provider_fields)
        payload["RecordId"] = numeric_id
        data = self._request("ModifyRecord", payload)
        return self._written_record(zone, payload, data)

    def delete_record(self, zone: Zone, record_id: str) -> None:
        self._request("DeleteRecord", {"Domain": zone.name, "RecordId": self._record_id(record_id)})

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.provider,
            implemented=True,
            record_types=list(self.record_types),
            fields=["name", "content", "ttl", "priority", "record_line", "line_id", "status", "weight", "remark"],
        )

    def _signed_headers(self, action: str, payload: bytes) -> dict[str, str]:
        timestamp = int(self.clock())
        date = datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
        url = httpx.URL(self.api_base)
        host = url.netloc.decode("ascii")
        content_type = "application/json; charset=utf-8"
        signed_headers = "content-type;host;x-tc-action"
        canonical_headers = f"content-type:{content_type}\nhost:{host}\nx-tc-action:{action.lower()}\n"
        canonical_request = "\n".join((
            "POST", url.path or "/", url.query.decode("ascii"), canonical_headers,
            signed_headers, hashlib.sha256(payload).hexdigest(),
        ))
        scope = f"{date}/dnspod/tc3_request"
        string_to_sign = "\n".join((
            "TC3-HMAC-SHA256", str(timestamp), scope, hashlib.sha256(canonical_request.encode()).hexdigest(),
        ))
        key = ("TC3" + self.secret_key).encode()
        for part in (date, "dnspod", "tc3_request"):
            key = hmac.new(key, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()
        return {
            "Content-Type": content_type,
            "Host": host,
            "X-TC-Action": action,
            "X-TC-Version": "2021-03-23",
            "X-TC-Timestamp": str(timestamp),
            "Authorization": (
                f"TC3-HMAC-SHA256 Credential={self.secret_id}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            ),
        }

    def _request(self, action: str, params: dict[str, Any], *, read: bool = False) -> dict[str, Any]:
        payload = json.dumps(params, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        attempts = 2 if read else 1
        for attempt in range(attempts):
            try:
                response = self.client.post(
                    self.api_base, content=payload, headers=self._signed_headers(action, payload), timeout=15.0,
                )
            except httpx.HTTPError:
                error = ProviderAPIError(503, "腾讯云 DNSPod 网络请求失败，请稍后重试", retryable=True)
            else:
                try:
                    envelope = response.json()
                    data = envelope.get("Response") if isinstance(envelope, dict) else None
                except ValueError:
                    data = None
                if isinstance(data, dict) and "Error" in data:
                    if not isinstance(data["Error"], dict) or not data["Error"].get("Code"):
                        raise self._malformed()
                    error = self._api_error(data["Error"], response.status_code)
                elif not response.is_success:
                    status = response.status_code
                    error = ProviderAPIError(
                        status, f"腾讯云 DNSPod 请求失败 (HTTP {status})", retryable=status == 429 or status >= 500,
                    )
                elif not isinstance(data, dict):
                    raise self._malformed()
                else:
                    return data
            if error.retryable and attempt + 1 < attempts:
                self.sleeper(0.25)
                continue
            raise error from None
        raise AssertionError("unreachable")

    def _api_error(self, data: dict[str, Any], http_status: int) -> ProviderAPIError:
        code = str(data.get("Code", "UnknownError"))
        if code.startswith("RequestLimitExceeded") or code.endswith("FrequencyLimit"):
            status, retryable = 429, True
        elif code.startswith("InternalError"):
            status, retryable = 503, True
        elif code.startswith(("AuthFailure", "UnauthorizedOperation", "OperationDenied")):
            status, retryable = 403, False
        elif code.startswith("ResourceNotFound"):
            status, retryable = 404, False
        else:
            status = http_status if http_status >= 400 else 400
            retryable = status == 429 or status >= 500
        message = f"腾讯云 DNSPod {code}: {data.get('Message', '请求失败')}"
        for secret in sorted(self.credential_values.values(), key=len, reverse=True):
            if secret:
                message = message.replace(secret, "[REDACTED]")
        return ProviderAPIError(status, message[:1000], retryable=retryable)

    @staticmethod
    def _malformed() -> ProviderAPIError:
        return ProviderAPIError(502, "腾讯云 DNSPod 返回了无效响应")

    def _items(self, data: dict[str, Any], key: str) -> list[dict[str, Any]]:
        items = data.get(key)
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise self._malformed()
        return items

    def _last_page(self, items: list[dict[str, Any]], offset: int, total: Any) -> bool:
        if not items:
            return True
        if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
            return offset >= total
        return len(items) < self.page_size

    def _normalize_record(self, zone: Zone, item: dict[str, Any]) -> DNSRecord:
        record_id = item.get("RecordId", item.get("Id"))
        record_type = item.get("Type", item.get("RecordType"))
        name = item.get("Name", item.get("SubDomain"))
        if record_id is None or not record_type or name is None or "Value" not in item or "TTL" not in item:
            raise self._malformed()
        status = item.get("Status")
        if status is None:
            status = "DISABLE" if item.get("Enabled") == 0 else "ENABLE"
        fields = {
            "record_line": item.get("Line", item.get("RecordLine", "默认")),
            "status": status,
        }
        for target, keys in (
            ("line_id", ("LineId", "RecordLineId")), ("remark", ("Remark",)), ("weight", ("Weight",)),
        ):
            for key in keys:
                if item.get(key) is not None:
                    fields[target] = item[key]
                    break
        try:
            return DNSRecord(
                id=str(record_id), zone=zone.name, type=record_type, name=name or "@",
                content=item["Value"], ttl=item["TTL"], priority=item.get("MX") if record_type == "MX" else None,
                status="active" if str(status).upper() == "ENABLE" else "pending", provider_fields=fields,
            )
        except (TypeError, ValueError, ValidationError):
            raise self._malformed() from None

    def _validate_draft(self, draft: DNSRecordDraft) -> None:
        if draft.type.upper() not in self.record_types:
            raise ValueError("腾讯云 DNSPod 不支持此记录类型")
        if not 1 <= draft.ttl <= 604800:
            raise ValueError("腾讯云 DNSPod TTL 必须为 1–604800 秒")
        if draft.type.upper() == "MX" and (draft.priority is None or not 0 <= draft.priority <= 65535):
            raise ValueError("MX 优先级必须为 0–65535")

    def _write_payload(
        self, zone: Zone, draft: DNSRecordDraft, existing_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._validate_draft(draft)
        fields = dict(existing_fields or {})
        # A line ID takes priority over its name at DNSPod. Discard an old ID
        # when the caller selects a different line by name.
        if ("record_line" in draft.provider_fields and "line_id" not in draft.provider_fields
                and draft.provider_fields["record_line"] != fields.get("record_line")):
            fields.pop("line_id", None)
        fields.update(draft.provider_fields)
        line = fields.get("record_line", "默认")
        if not isinstance(line, str) or not line.strip():
            raise ValueError("腾讯云 DNSPod 解析线路不能为空")
        payload: dict[str, Any] = {
            "Domain": zone.name, "SubDomain": draft.name or "@", "RecordType": draft.type.upper(),
            "RecordLine": line, "Value": draft.content, "TTL": draft.ttl,
        }
        if draft.type.upper() == "MX":
            payload["MX"] = draft.priority
        if fields.get("line_id"):
            payload["RecordLineId"] = str(fields["line_id"])
        if "status" in fields:
            status = str(fields["status"]).upper()
            if status not in {"ENABLE", "DISABLE"}:
                raise ValueError("腾讯云 DNSPod 记录状态必须为 ENABLE 或 DISABLE")
            payload["Status"] = status
        if fields.get("weight") is not None:
            weight = fields["weight"]
            if not isinstance(weight, int) or isinstance(weight, bool) or not 0 <= weight <= 100:
                raise ValueError("腾讯云 DNSPod 权重必须为 0–100")
            payload["Weight"] = weight
        if fields.get("remark") is not None:
            payload["Remark"] = str(fields["remark"])
        return payload

    def _written_record(self, zone: Zone, payload: dict[str, Any], data: dict[str, Any]) -> DNSRecord:
        if not data.get("RecordId"):
            raise self._malformed()
        # DNSPod's record index can lag writes. Use the authoritative returned
        # ID and accepted payload rather than issuing a list/search request.
        return self._normalize_record(zone, {**payload, "Id": data["RecordId"]})

    @staticmethod
    def _record_id(record_id: str) -> int:
        if not str(record_id).isascii() or not str(record_id).isdecimal() or int(record_id) <= 0:
            raise ValueError("腾讯云 DNSPod 记录 ID 无效")
        return int(record_id)
