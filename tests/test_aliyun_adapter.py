from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from backend.providers.base import DNSRecordDraft, Zone
from backend.providers.errors import ProviderAPIError


ZONE = Zone(id="domain-1", name="example.com")


def make_adapter(handler, **kwargs):
    try:
        from backend.providers.aliyun import AliyunAdapter
    except ImportError as exc:
        raise AssertionError("Aliyun DNS adapter is not implemented") from exc
    return AliyunAdapter(
        account=SimpleNamespace(api_base=""),
        credential_values={"access_key_id": "test-id", "access_key_secret": "test-secret"},
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=lambda _: None,
        **kwargs,
    )


def params(request):
    assert request.method == "POST"
    assert str(request.url) == "https://alidns.aliyuncs.com/"
    return {key: value[0] for key, value in parse_qs(request.content.decode()).items()}


def record(**changes):
    return {
        "RecordId": "record-1", "DomainName": "example.com", "RR": "@",
        "Type": "MX", "Value": "mail.example.com", "TTL": 600,
        "Priority": 10, "Line": "telecom", "Status": "ENABLE", "Locked": False,
        **changes,
    }


def test_aliyun_signs_requests_and_paginates_domains():
    requests = []

    def handler(request):
        values = params(request)
        requests.append(values)
        page = int(values["PageNumber"])
        return httpx.Response(200, json={
            "TotalCount": 2, "PageSize": 1, "PageNumber": page,
            "Domains": {"Domain": [{"DomainId": f"domain-{page}",
                "DomainName": "example.com" if page == 1 else "example.net",
                "RecordCount": 3, "PunyCode": "example.com"}]},
        })

    adapter = make_adapter(handler, clock=lambda: datetime(2026, 11, 4, tzinfo=timezone.utc),
                           nonce_factory=lambda: "fixed-nonce")
    zones = adapter.list_zones()

    assert [zone.name for zone in zones] == ["example.com", "example.net"]
    assert zones[0].id == "domain-1"
    assert zones[0].record_count == 3
    assert [item["PageNumber"] for item in requests] == ["1", "2"]
    assert requests[0]["Signature"] == "3cSgozyMuC+l+wPib0MqbYQg6+M="
    assert requests[0]["AccessKeyId"] == "test-id"
    assert "test-secret" not in str(requests)


def test_aliyun_lists_all_record_pages_and_preserves_routing_and_disabled_status():
    def handler(request):
        values = params(request)
        assert values["Action"] == "DescribeDomainRecords"
        assert values["DomainName"] == "example.com"
        page = int(values["PageNumber"])
        return httpx.Response(200, json={
            "TotalCount": 2, "PageSize": 1, "PageNumber": page,
            "DomainRecords": {"Record": [record(RecordId=f"record-{page}",
                Status="DISABLE" if page == 2 else "ENABLE")]},
        })

    records = make_adapter(handler).list_records(ZONE)

    assert len(records) == 2
    assert records[0].name == "@"
    assert records[0].content == "mail.example.com"
    assert records[0].priority == 10
    assert records[0].provider_fields["line"] == "telecom"
    assert records[1].status == "disabled"


def test_aliyun_creates_mx_record_with_priority_and_line():
    requests = []

    def handler(request):
        values = params(request)
        requests.append(values)
        return httpx.Response(200, json={"RequestId": "req", "RecordId": "new-1"})

    created = make_adapter(handler).create_record(ZONE, DNSRecordDraft(
        type="MX", name="@", content="mail.example.com", ttl=600, priority=5,
        provider_fields={"line": "default"},
    ))

    assert created.id == "new-1"
    assert created.zone == "example.com"
    assert created.priority == 5
    assert requests[0]["Action"] == "AddDomainRecord"
    assert requests[0]["DomainName"] == "example.com"
    assert requests[0]["RR"] == "@"
    assert requests[0]["Type"] == "MX"
    assert requests[0]["Value"] == "mail.example.com"
    assert requests[0]["Priority"] == "5"
    assert requests[0]["TTL"] == "600"


@pytest.mark.parametrize("priority", [0, 51, 65535])
@pytest.mark.parametrize("operation", ["create", "update"])
def test_aliyun_rejects_mx_priority_outside_provider_range_without_mutation(priority, operation):
    actions = []

    def handler(request):
        values = params(request)
        actions.append(values["Action"])
        return httpx.Response(200, json=record())

    adapter = make_adapter(handler)
    draft = DNSRecordDraft(type="MX", name="@", content="mail.example.com", priority=priority)
    with pytest.raises(ValueError, match="MX priority.*1.*50"):
        if operation == "create":
            adapter.create_record(ZONE, draft)
        else:
            adapter.update_record(ZONE, "record-1", draft)
    assert not any(action in {"AddDomainRecord", "UpdateDomainRecord"} for action in actions)


@pytest.mark.parametrize("priority", [1, 50, None])
def test_aliyun_accepts_mx_priority_boundaries_and_default(priority):
    requests = []

    def handler(request):
        requests.append(params(request))
        return httpx.Response(200, json={"RecordId": "new-1"})

    created = make_adapter(handler).create_record(ZONE, DNSRecordDraft(
        type="MX", name="@", content="mail.example.com", priority=priority,
    ))
    assert created.priority == (priority if priority is not None else 10)
    assert requests[0]["Priority"] == str(created.priority)


def test_aliyun_updates_record_without_resetting_its_routing_line():
    requests = []

    def handler(request):
        values = params(request)
        requests.append(values)
        if values["Action"] == "DescribeDomainRecordInfo":
            return httpx.Response(200, json=record(Status="DISABLE"))
        return httpx.Response(200, json={"RequestId": "req", "RecordId": "record-1"})

    updated = make_adapter(handler).update_record(ZONE, "record-1", DNSRecordDraft(
        type="MX", name="@", content="mail2.example.com", ttl=900, priority=20,
    ))

    assert updated.content == "mail2.example.com"
    assert updated.status == "disabled"
    assert updated.provider_fields["line"] == "telecom"
    assert [item["Action"] for item in requests] == ["DescribeDomainRecordInfo", "UpdateDomainRecord"]
    assert requests[1]["Line"] == "telecom"
    assert requests[1]["RecordId"] == "record-1"
    assert requests[1]["Priority"] == "20"


@pytest.mark.parametrize("operation", ["update", "delete"])
def test_aliyun_rejects_cross_zone_record_mutations(operation):
    actions = []

    def handler(request):
        values = params(request)
        actions.append(values["Action"])
        return httpx.Response(200, json=record(DomainName="other.example"))

    adapter = make_adapter(handler)
    with pytest.raises(ProviderAPIError) as error:
        if operation == "update":
            adapter.update_record(ZONE, "record-1", DNSRecordDraft(
                type="A", name="@", content="192.0.2.1"))
        else:
            adapter.delete_record(ZONE, "record-1")

    assert error.value.status_code == 404
    assert actions == ["DescribeDomainRecordInfo"]


def test_aliyun_deletes_only_requested_record_after_ownership_check():
    actions = []

    def handler(request):
        values = params(request)
        actions.append(values["Action"])
        assert values["RecordId"] == "record-1"
        return httpx.Response(200, json=record() if len(actions) == 1 else {"RecordId": "record-1"})

    make_adapter(handler).delete_record(ZONE, "record-1")
    assert actions == ["DescribeDomainRecordInfo", "DeleteDomainRecord"]


def test_aliyun_retries_throttled_reads_once():
    requests = []

    def handler(request):
        requests.append(params(request))
        if len(requests) == 1:
            return httpx.Response(400, json={"Code": "Throttling.User", "Message": "Too many requests"})
        return httpx.Response(200, json={"Domains": {"Domain": []}, "TotalCount": 0})

    assert make_adapter(handler).list_zones() == []
    assert len(requests) == 2
    assert requests[0]["SignatureNonce"] != requests[1]["SignatureNonce"]


def test_aliyun_never_retries_failed_write():
    requests = []

    def handler(request):
        requests.append(params(request))
        return httpx.Response(503, json={"Code": "ServiceUnavailable", "Message": "Try later"})

    with pytest.raises(ProviderAPIError) as error:
        make_adapter(handler).create_record(ZONE, DNSRecordDraft(type="A", name="@", content="192.0.2.1"))

    assert len(requests) == 1
    assert error.value.status_code == 503
    assert error.value.retryable is True


def test_aliyun_verification_exposes_api_failure_without_credentials():
    def handler(request):
        return httpx.Response(403, json={"Code": "Forbidden.RAM", "Message": "Access denied"})

    status = make_adapter(handler).verify_connection()

    assert status.status == "error"
    assert "Access denied" in status.error
    assert "test-secret" not in status.error
    assert "test-id" not in status.error


@pytest.mark.parametrize("changes", [{"ttl": 1}, {"provider_fields": {"line": ""}}, {"type": "SOA"}])
def test_aliyun_rejects_invalid_record_before_request(changes):
    requests = []
    adapter = make_adapter(lambda request: requests.append(request))
    draft = DNSRecordDraft.model_construct(type="A", name="@", content="192.0.2.1", ttl=600,
        priority=None, provider_fields={}, **{})
    draft = draft.model_copy(update=changes)

    with pytest.raises(ValueError):
        adapter.create_record(ZONE, draft)
    assert requests == []


def test_aliyun_rejects_malformed_response():
    with pytest.raises(ProviderAPIError) as error:
        make_adapter(lambda request: httpx.Response(200, text="not json")).list_zones()
    assert error.value.status_code == 502


def test_aliyun_retries_plain_text_gateway_failures_on_reads():
    requests = []

    def handler(request):
        requests.append(params(request))
        if len(requests) == 1:
            return httpx.Response(503, text="upstream unavailable")
        return httpx.Response(200, json={"Domains": {"Domain": []}, "TotalCount": 0})

    assert make_adapter(handler).list_zones() == []
    assert len(requests) == 2


def test_aliyun_does_not_retry_write_transport_failure():
    requests = []

    def handler(request):
        requests.append(params(request))
        raise httpx.ReadTimeout("lost connection", request=request)

    with pytest.raises(ProviderAPIError) as error:
        make_adapter(handler).create_record(ZONE, DNSRecordDraft(type="A", name="@", content="192.0.2.1"))

    assert len(requests) == 1
    assert error.value.status_code == 503


@pytest.mark.parametrize("payload", [
    {},
    {"Domains": {}},
    {"Domains": {"Domain": []}, "TotalCount": "not an integer"},
    {"Domains": {"Domain": [{"DomainName": "example.com", "RecordCount": "invalid"}]}},
])
def test_aliyun_maps_invalid_domain_response_fields_to_provider_error(payload):
    with pytest.raises(ProviderAPIError) as error:
        make_adapter(lambda request: httpx.Response(200, json=payload)).list_zones()
    assert error.value.status_code == 502


@pytest.mark.parametrize("changes", [{"TTL": "invalid"}, {"RecordId": None}, {"Value": None}])
def test_aliyun_maps_invalid_record_response_fields_to_provider_error(changes):
    payload = {"DomainRecords": {"Record": [record(**changes)]}, "TotalCount": 1}
    with pytest.raises(ProviderAPIError) as error:
        make_adapter(lambda request: httpx.Response(200, json=payload)).list_records(ZONE)
    assert error.value.status_code == 502


def test_aliyun_capabilities_advertise_implemented_record_operations():
    adapter = make_adapter(lambda request: httpx.Response(200, json={"Domains": {"Domain": []}}))
    assert adapter.capabilities().implemented is True
    assert set(adapter.capabilities().record_types) == {"A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA"}
