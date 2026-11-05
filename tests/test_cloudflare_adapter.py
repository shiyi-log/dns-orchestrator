from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from backend.providers.base import DNSRecordDraft, Zone
from backend.providers.cloudflare import CloudflareAdapter


def cloudflare_response(result, *, page=1, total_pages=1):
    return {
        "success": True,
        "errors": [],
        "messages": [],
        "result": result,
        "result_info": {"page": page, "per_page": 50, "total_pages": total_pages},
    }


def make_adapter(handler, *, account_id=None):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CloudflareAdapter(
        account=SimpleNamespace(api_base="https://api.cloudflare.com"),
        credential_values={"token": "cf-test-token", **({"account_id": account_id} if account_id else {})},
        http_client=client,
    )


def test_lists_all_zones_and_record_counts_across_pages():
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/zones"):
            page = int(request.url.params["page"])
            zones = [{"id": "zone-1", "name": "example.com", "status": "active"}] if page == 1 else [
                {"id": "zone-2", "name": "example.net", "status": "pending"}
            ]
            return httpx.Response(200, json=cloudflare_response(zones, page=page, total_pages=2))
        zone_id = request.url.path.split("/")[-2]
        return httpx.Response(200, json=cloudflare_response([{"id": "r1"}] if zone_id == "zone-1" else []))

    adapter = make_adapter(handler, account_id="account-123")

    zones = adapter.list_zones()

    assert [(zone.id, zone.name, zone.record_count) for zone in zones] == [
        ("zone-1", "example.com", 1),
        ("zone-2", "example.net", 0),
    ]
    zone_requests = [request for request in requests if request.url.path.endswith("/zones")]
    assert [request.url.params["page"] for request in zone_requests] == ["1", "2"]
    assert zone_requests[0].url.params["account.id"] == "account-123"
    assert zone_requests[0].headers["Authorization"] == "Bearer cf-test-token"


def test_verifies_token_with_read_only_zone_request():
    seen_methods = []

    def handler(request):
        seen_methods.append(request.method)
        return httpx.Response(200, json=cloudflare_response([{"id": "z1", "name": "example.com", "status": "active"}]))

    status = make_adapter(handler).verify_connection()

    assert status.provider == "cloudflare"
    assert status.status == "active"
    assert status.zone_count == 1
    assert seen_methods == ["GET", "GET"]


def test_normalizes_cloudflare_records_and_preserves_proxy_metadata():
    record = {
        "id": "record-1",
        "type": "A",
        "name": "www.example.com",
        "content": "198.51.100.2",
        "ttl": 1,
        "proxied": True,
    }

    def handler(request):
        return httpx.Response(200, json=cloudflare_response([record]))

    adapter = make_adapter(handler)
    records = adapter.list_records(Zone(id="zone-1", name="example.com"))

    assert records[0].id == "record-1"
    assert records[0].zone == "example.com"
    assert records[0].name == "www"
    assert records[0].content == "198.51.100.2"
    assert records[0].ttl == 1  # Cloudflare uses 1 to represent automatic TTL.
    assert records[0].provider_fields["proxied"] is True


def test_creates_mx_record_with_priority_and_non_idempotent_post():
    seen = []

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            if request.url.path.endswith("/zones"):
                return httpx.Response(200, json=cloudflare_response([{"id": "zone-1", "name": "example.com", "status": "active"}]))
            return httpx.Response(200, json=cloudflare_response([]))
        payload = request.read()
        assert request.method == "POST"
        assert request.url.path.endswith("/zones/zone-1/dns_records")
        assert httpx.Response(200, content=payload).json() == {
            "type": "MX", "name": "example.com", "content": "mail.example.com", "ttl": 3600, "priority": 10
        }
        return httpx.Response(200, json=cloudflare_response({
            "id": "mx-1", "type": "MX", "name": "example.com", "content": "mail.example.com", "ttl": 3600, "priority": 10, "proxied": False
        }))

    adapter = make_adapter(handler)
    zone = adapter.list_zones()[0]
    result = adapter.create_record(zone, DNSRecordDraft(type="MX", name="@", content="mail.example.com", ttl=3600, priority=10))

    assert result.id == "mx-1"
    assert result.priority == 10
    assert [request.method for request in seen].count("POST") == 1


def test_updates_with_patch_and_deletes_by_cloudflare_record_id():
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "GET":
            if request.url.path.endswith("/zones"):
                return httpx.Response(200, json=cloudflare_response([{"id": "zone-1", "name": "example.com", "status": "active"}]))
            return httpx.Response(200, json=cloudflare_response([]))
        if request.method == "PATCH":
            assert request.url.path.endswith("/zones/zone-1/dns_records/r-123")
            assert json.loads(request.read()) == {
                "content": "198.51.100.9", "name": "api.example.com", "ttl": 600, "type": "A"
            }
            return httpx.Response(200, json=cloudflare_response({
                "id": "r-123", "type": "A", "name": "api.example.com", "content": "198.51.100.9", "ttl": 600, "proxied": True
            }))
        assert request.method == "DELETE"
        assert request.url.path.endswith("/zones/zone-1/dns_records/r-123")
        return httpx.Response(200, json=cloudflare_response({"id": "r-123"}))

    adapter = make_adapter(handler)
    zone = adapter.list_zones()[0]
    updated = adapter.update_record(zone, "r-123", DNSRecordDraft(type="A", name="api", content="198.51.100.9", ttl=600))
    adapter.delete_record(zone, "r-123")

    assert updated.content == "198.51.100.9"
    assert [request.method for request in requests].count("PATCH") == 1
    assert [request.method for request in requests].count("DELETE") == 1


def test_record_pagination_keeps_apex_and_relative_names():
    pages = []

    def handler(request):
        page = int(request.url.params["page"])
        pages.append(page)
        return httpx.Response(200, json=cloudflare_response([{
            "id": f"r-{page}", "type": "TXT", "name": "example.com" if page == 1 else "a.b.example.com",
            "content": "verification", "ttl": 600,
        }], page=page, total_pages=2))

    records = make_adapter(handler).list_records(Zone(id="zone-1", name="example.com"))

    assert pages == [1, 2]
    assert [record.name for record in records] == ["@", "a.b"]


def test_read_retries_temporary_errors_but_create_is_not_retried():
    methods = []

    def handler(request):
        methods.append(request.method)
        if methods == ["GET"] or request.method == "POST":
            return httpx.Response(503, json={"success": False, "errors": [{"code": 1000, "message": "Service unavailable"}]})
        return httpx.Response(200, json=cloudflare_response([]))

    adapter = make_adapter(handler)
    adapter.sleeper = lambda _: None
    zone = Zone(id="zone-1", name="example.com")
    assert adapter.list_records(zone) == []
    with pytest.raises(Exception, match="Service unavailable"):
        adapter.create_record(zone, DNSRecordDraft(type="TXT", name="@", content="verification"))

    assert methods == ["GET", "GET", "POST"]


def test_success_false_is_an_error_and_credentials_are_redacted():
    def handler(request):
        return httpx.Response(200, json={
            "success": False,
            "errors": [{"code": 10000, "message": "Authentication error cf-test-token"}],
            "result": None,
        })

    adapter = make_adapter(handler)
    status = adapter.verify_connection()

    assert status.status == "error"
    assert "Authentication error" in status.error
    assert "cf-test-token" not in status.error


def test_permission_error_is_not_hidden_as_an_empty_zone_list():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(403, json={"success": False, "errors": [{"code": 9109, "message": "Invalid access token permissions"}]})

    with pytest.raises(Exception, match="Invalid access token permissions"):
        make_adapter(handler).list_zones()

    assert len(requests) == 1


@pytest.mark.parametrize(
    ("record_type", "content", "expected_data"),
    [
        ("SRV", "10 5 443 target.example.com.", {"priority": 10, "weight": 5, "port": 443, "target": "target.example.com."}),
        ("CAA", '0 issue "letsencrypt.org"', {"flags": 0, "tag": "issue", "value": "letsencrypt.org"}),
    ],
)
def test_structured_record_content_is_parsed_instead_of_reusing_old_data(record_type, content, expected_data):
    def handler(request):
        payload = json.loads(request.content)
        assert payload["data"] == expected_data
        assert "content" not in payload
        return httpx.Response(200, json=cloudflare_response({
            "id": "structured-1", "type": record_type, "name": "_sip._tcp.example.com",
            "ttl": 600, "content": content, "data": expected_data,
        }))

    draft = DNSRecordDraft(
        type=record_type, name="_sip._tcp", content=content,
        provider_fields={"data": {"value": "stale-value", "target": "old.example.com"}},
    )
    record = make_adapter(handler).update_record(Zone(id="zone-1", name="example.com"), "structured-1", draft)

    assert record.content == content


def test_invalid_structured_record_is_rejected_before_http_request():
    def handler(request):
        pytest.fail("Invalid SRV content must not reach the provider")

    adapter = make_adapter(handler)
    with pytest.raises(ValueError, match="SRV"):
        adapter.create_record(Zone(id="zone-1", name="example.com"), DNSRecordDraft(type="SRV", name="_sip._tcp", content="invalid"))
