from __future__ import annotations

import json
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional
from urllib.parse import quote

import httpx

from .base import DNSProviderAdapter, DNSRecord, DNSRecordDraft, ProviderCapabilities, ProviderStatus, Zone
from .errors import ProviderAPIError


RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
RECORD_TYPES = ["A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA"]
ZONE_COUNT_WORKERS = 4


class CloudflareAdapter(DNSProviderAdapter):
    provider = "cloudflare"

    def __init__(
        self,
        account: Any,
        credential_values: dict[str, str],
        http_client: Optional[httpx.Client] = None,
        sleeper: Callable[[float], None] = time.sleep,
        token_provider: Optional[Callable[[], str]] = None,
    ):
        self.account = account
        self.credential_values = credential_values
        self.token = credential_values.get("token", "").strip()
        if not self.token:
            raise ValueError("Cloudflare API token is required")
        api_base = (account.api_base or "https://api.cloudflare.com").rstrip("/")
        self.api_base = api_base if api_base.endswith("/client/v4") else f"{api_base}/client/v4"
        self.http = http_client or httpx.Client(timeout=15)
        self.sleeper = sleeper
        self.token_provider = token_provider

    def verify_connection(self) -> ProviderStatus:
        try:
            return ProviderStatus(provider=self.provider, status="active", zone_count=len(self.list_zones()))
        except Exception as exc:
            return ProviderStatus(provider=self.provider, status="error", error=self._redact(str(exc)))

    def list_zones(self) -> list[Zone]:
        params = {}
        if self.credential_values.get("account_id"):
            params["account.id"] = self.credential_values["account_id"]
        zones = [
            Zone(
                id=str(item["id"]),
                name=item["name"],
                status=item.get("status", "active"),
                provider_fields={key: item[key] for key in ("account", "name_servers", "plan") if key in item},
            )
            for item in self._paginate("/zones", params=params, per_page=50)
        ]

        if len(zones) < 2:
            for zone in zones:
                zone.record_count = len(self._paginate(self._records_path(zone.id)))
            return zones
        with ThreadPoolExecutor(max_workers=ZONE_COUNT_WORKERS) as executor:
            for start in range(0, len(zones), ZONE_COUNT_WORKERS):
                self._count_records(zones[start:start + ZONE_COUNT_WORKERS], executor)
        return zones

    def _count_records(self, pending: list[Zone], executor: ThreadPoolExecutor) -> None:
        page = 1
        while pending:
            # 每轮翻页前在请求线程刷新 OAuth，工作线程只读 DNS，不访问数据库。
            token = self._access_token()
            requests = [
                (zone, executor.submit(self._page, self._records_path(zone.id), page, token=token))
                for zone in pending
            ]
            pending = []
            for zone, future in requests:
                items, has_more = future.result()
                # 直接累计原始条目数，计入未知记录类型，不保留整个域名的记录。
                zone.record_count += len(items)
                if has_more:
                    pending.append(zone)
            page += 1

    def list_records(self, zone: Zone) -> list[DNSRecord]:
        return [self._normalize_record(zone, item) for item in self._paginate(self._records_path(zone.id))]

    def create_record(self, zone: Zone, draft: DNSRecordDraft) -> DNSRecord:
        response = self._request("POST", self._records_path(zone.id), json=self._write_payload(zone, draft))
        return self._normalize_record(zone, self._record_result(response))

    def update_record(self, zone: Zone, record_id: str, draft: DNSRecordDraft) -> DNSRecord:
        # PATCH leaves proxy settings, comments and tags intact when the unified
        # editor does not supply them. PUT would replace those provider fields.
        response = self._request("PATCH", self._records_path(zone.id, record_id), json=self._write_payload(zone, draft))
        return self._normalize_record(zone, self._record_result(response))

    def delete_record(self, zone: Zone, record_id: str) -> None:
        self._request("DELETE", self._records_path(zone.id, record_id))

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.provider,
            implemented=True,
            record_types=RECORD_TYPES,
            fields=["name", "content", "ttl", "priority", "proxied", "comment", "tags", "settings"],
        )

    @staticmethod
    def _records_path(zone_id: str, record_id: Optional[str] = None) -> str:
        path = f"/zones/{quote(zone_id, safe='')}/dns_records"
        return f"{path}/{quote(record_id, safe='')}" if record_id is not None else path

    @staticmethod
    def _full_name(zone: Zone, name: str) -> str:
        name = name.strip().rstrip(".")
        zone_name = zone.name.rstrip(".")
        if name in {"", "@"}:
            return zone_name
        if name.lower() == zone_name.lower() or name.lower().endswith(f".{zone_name.lower()}"):
            return name
        return f"{name}.{zone_name}"

    def _write_payload(self, zone: Zone, draft: DNSRecordDraft) -> dict[str, Any]:
        record_type = draft.type.upper()
        if record_type not in RECORD_TYPES:
            raise ValueError(f"Cloudflare does not support editing {record_type} records in this application")
        if draft.ttl != 1 and not 60 <= draft.ttl <= 86400:
            raise ValueError("Cloudflare TTL must be 1 (automatic) or between 60 and 86400 seconds")
        payload: dict[str, Any] = {"type": record_type, "name": self._full_name(zone, draft.name), "ttl": draft.ttl}
        if record_type in {"SRV", "CAA"}:
            payload["data"] = self._structured_data(record_type, draft.content)
        else:
            payload["content"] = draft.content
        if record_type == "MX":
            if draft.priority is None or not 0 <= draft.priority <= 65535:
                raise ValueError("MX priority must be between 0 and 65535")
            payload["priority"] = draft.priority
        for field in ("comment", "tags", "settings"):
            if field in draft.provider_fields:
                payload[field] = draft.provider_fields[field]
        if record_type in {"A", "AAAA", "CNAME"} and "proxied" in draft.provider_fields:
            payload["proxied"] = draft.provider_fields["proxied"]
        return payload

    @staticmethod
    def _structured_data(record_type: str, content: str) -> dict[str, Any]:
        try:
            parts = shlex.split(content)
            if record_type == "SRV" and len(parts) == 4:
                priority, weight, port = (int(value) for value in parts[:3])
                if all(0 <= value <= 65535 for value in (priority, weight, port)):
                    return {"priority": priority, "weight": weight, "port": port, "target": parts[3]}
            if record_type == "CAA" and len(parts) == 3:
                flags = int(parts[0])
                if 0 <= flags <= 255 and parts[1]:
                    return {"flags": flags, "tag": parts[1], "value": parts[2]}
        except ValueError:
            pass
        example = '10 5 443 target.example.com.' if record_type == "SRV" else '0 issue "letsencrypt.org"'
        raise ValueError(f"{record_type} content must use the format: {example}")

    @staticmethod
    def _normalize_record(zone: Zone, item: dict[str, Any]) -> DNSRecord:
        name = str(item["name"]).rstrip(".")
        zone_name = zone.name.rstrip(".")
        if name.lower() == zone_name.lower():
            name = "@"
        elif name.lower().endswith(f".{zone_name.lower()}"):
            name = name[:-(len(zone_name) + 1)]
        record_type = item["type"]
        content = item.get("content")
        data = item.get("data") or {}
        if content is None and record_type == "SRV":
            content = f"{data['priority']} {data['weight']} {data['port']} {data['target']}"
        elif content is None and record_type == "CAA":
            content = f"{data['flags']} {data['tag']} {json.dumps(data['value'], ensure_ascii=False)}"
        return DNSRecord(
            id=str(item["id"]), zone=zone.name, type=record_type, name=name,
            content=str(content or ""), ttl=item.get("ttl", 1), priority=item.get("priority"),
            provider_fields={key: item[key] for key in ("proxied", "proxiable", "comment", "tags", "settings", "data") if key in item},
        )

    @staticmethod
    def _record_result(response: dict[str, Any]) -> dict[str, Any]:
        result = response.get("result")
        if not isinstance(result, dict) or not result.get("id"):
            raise ProviderAPIError(502, "Cloudflare returned an invalid DNS record response")
        return result

    def _page(
        self, path: str, page: int, *, params: Optional[dict[str, Any]] = None, per_page: int = 100,
        token: str | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        query = {**(params or {}), "page": page, "per_page": per_page}
        payload = self._request("GET", path, params=query, token=token)
        items = payload.get("result")
        if not isinstance(items, list):
            raise ProviderAPIError(502, "Cloudflare returned an invalid paginated response")
        total_pages = (payload.get("result_info") or {}).get("total_pages")
        has_more = bool(items) and (page < int(total_pages) if total_pages is not None else len(items) >= per_page)
        return items, has_more

    def _paginate(
        self, path: str, *, params: Optional[dict[str, Any]] = None, per_page: int = 100,
    ) -> list[dict[str, Any]]:
        page = 1
        rows = []
        while True:
            items, has_more = self._page(path, page, params=params, per_page=per_page)
            rows.extend(items)
            if not has_more:
                return rows
            page += 1

    def _access_token(self) -> str:
        return self.token_provider() if self.token_provider is not None else self.token

    def _redact(self, message: str, token: str | None = None) -> str:
        for secret in sorted({self.token, token or ""}, key=len, reverse=True):
            if secret:
                message = message.replace(secret, "[REDACTED]")
        return message

    def _request(
        self, method: str, path: str, *, params: Optional[dict[str, Any]] = None, json: Optional[dict[str, Any]] = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        # 请求头与错误脱敏始终使用同一枚令牌，避免并发刷新互相覆盖。
        if token is None:
            token = self._access_token()
        attempts = 2 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                response = self.http.request(
                    method, f"{self.api_base}{path}", params=params, json=json,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                if attempt + 1 < attempts:
                    self.sleeper(0.05)
                    continue
                raise ProviderAPIError(503, self._redact(f"Cloudflare request failed: {exc}", token), retryable=True) from exc
            retryable = response.status_code in RETRYABLE_STATUS_CODES
            if retryable and attempt + 1 < attempts:
                self.sleeper(0.05)
                continue
            try:
                payload = response.json()
            except ValueError:
                raise ProviderAPIError(
                    response.status_code if response.is_error else 502,
                    f"Cloudflare returned an invalid response (HTTP {response.status_code})", retryable=retryable,
                )
            if response.is_error or not isinstance(payload, dict) or payload.get("success") is not True:
                errors = payload.get("errors", []) if isinstance(payload, dict) else []
                messages = [str(error.get("message", "")) for error in errors if isinstance(error, dict)]
                message = "; ".join(filter(None, messages)) or f"Cloudflare request failed (HTTP {response.status_code})"
                status_code = response.status_code if response.is_error else 400
                raise ProviderAPIError(status_code, self._redact(message, token), retryable=retryable)
            return payload
        raise ProviderAPIError(503, "Cloudflare request failed", retryable=True)
