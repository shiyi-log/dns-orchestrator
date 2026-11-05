import json
from types import SimpleNamespace

import httpx
import pytest

from backend.providers.base import DNSRecordDraft, Zone


def adapter_with(handler, **kwargs):
    from backend.providers.tencent import TencentAdapter

    return TencentAdapter(
        SimpleNamespace(api_base="https://dnspod.tencentcloudapi.com"),
        {"secret_id": "test-id", "secret_key": "test-secret"},
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleeper=lambda _: None,
        clock=lambda: 1551113065,
        **kwargs,
    )


def response(payload):
    return httpx.Response(200, json={"Response": payload})


def record(**fields):
    return {
        "RecordId": 17,
        "Name": "mail",
        "Type": "MX",
        "Value": "mail.example.com.",
        "TTL": 600,
        "MX": 10,
        "Line": "电信",
        "LineId": "10=0",
        "Status": "DISABLE",
        "Remark": "邮件",
        "Weight": 20,
        **fields,
    }


def test_tencent_signs_requests_and_paginates_domains():
    requests = []

    def handler(request):
        requests.append(request)
        payload = json.loads(request.content)
        assert request.method == "POST"
        assert str(request.url) == "https://dnspod.tencentcloudapi.com/"
        assert request.headers["x-tc-version"] == "2021-03-23"
        assert request.headers["x-tc-action"] == "DescribeDomainList"
        assert request.headers["x-tc-timestamp"] == "1551113065"
        if payload["Offset"] == 0:
            assert request.headers["authorization"] == (
                "TC3-HMAC-SHA256 Credential=test-id/2019-02-25/dnspod/tc3_request, "
                "SignedHeaders=content-type;host;x-tc-action, "
                "Signature=1a2a1cb61c6af9d3194552fa75a59b487ef618bf32425019368075a83e17ecb8"
            )
            items = [{"DomainId": index + 1, "Name": f"d{index}.example", "Status": "ENABLE", "RecordCount": 2} for index in range(100)]
        else:
            assert payload["Offset"] == 100
            items = [{"DomainId": 101, "Name": "last.example", "Status": "PAUSE", "RecordCount": 3}]
        return response({"DomainList": items, "DomainCountInfo": {"DomainTotal": 101}})

    zones = adapter_with(handler).list_zones()

    assert len(zones) == 101
    assert zones[0].id == "1"
    assert zones[0].record_count == 2
    assert zones[-1].name == "last.example"
    assert zones[-1].status == "pending"
    assert len(requests) == 2


def test_tencent_paginates_records_and_preserves_line_disabled_status_and_metadata():
    offsets = []

    def handler(request):
        payload = json.loads(request.content)
        assert request.headers["x-tc-action"] == "DescribeRecordList"
        assert payload["Domain"] == "example.com"
        assert payload["ErrorOnEmpty"] == "no"
        offsets.append(payload["Offset"])
        if payload["Offset"] == 0:
            items = [record(RecordId=index + 1) for index in range(100)]
        else:
            items = [record(RecordId=101, TTL=1)]
        return response({"RecordList": items, "RecordCountInfo": {"TotalCount": 101}})

    records = adapter_with(handler).list_records(Zone(id="9", name="example.com"))

    assert offsets == [0, 100]
    assert len(records) == 101
    assert records[0].zone == "example.com"
    assert records[0].priority == 10
    assert records[0].status == "pending"
    assert records[0].provider_fields == {
        "record_line": "电信", "line_id": "10=0", "status": "DISABLE", "remark": "邮件", "weight": 20,
    }
    assert records[-1].ttl == 1


def test_tencent_create_record_maps_mx_and_line_and_returns_record_id():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        assert request.headers["x-tc-action"] == "CreateRecord"
        return response({"RecordId": 23})

    draft = DNSRecordDraft(type="MX", name="@", content="mail.example.com.", ttl=600, priority=10)
    created = adapter_with(handler).create_record(Zone(id="9", name="example.com"), draft)

    assert seen == [{"Domain": "example.com", "SubDomain": "@", "RecordType": "MX", "RecordLine": "默认", "Value": "mail.example.com.", "TTL": 600, "MX": 10}]
    assert created.id == "23"
    assert created.priority == 10
    assert created.content == "mail.example.com."


def test_tencent_update_fetches_existing_metadata_to_preserve_line_and_disabled_status():
    actions = []

    def handler(request):
        action = request.headers["x-tc-action"]
        payload = json.loads(request.content)
        actions.append(action)
        if action == "DescribeRecord":
            assert payload == {"Domain": "example.com", "RecordId": 17}
            return response({"RecordInfo": {
                "Id": 17, "SubDomain": "mail", "RecordType": "MX", "Value": "old.example.com.",
                "RecordLine": "电信", "RecordLineId": "10=0", "TTL": 600, "MX": 10,
                "Enabled": 0, "Weight": 20, "Remark": "邮件",
            }})
        assert action == "ModifyRecord"
        assert payload == {
            "Domain": "example.com", "SubDomain": "mail", "RecordType": "MX", "Value": "new.example.com.",
            "RecordLine": "电信", "RecordLineId": "10=0", "TTL": 600, "MX": 20,
            "Status": "DISABLE", "Weight": 20, "Remark": "邮件", "RecordId": 17,
        }
        return response({"RecordId": 17})

    updated = adapter_with(handler).update_record(
        Zone(id="9", name="example.com"), "17", DNSRecordDraft(type="MX", name="mail", content="new.example.com.", priority=20),
    )

    assert actions == ["DescribeRecord", "ModifyRecord"]
    assert updated.id == "17"
    assert updated.provider_fields["line_id"] == "10=0"
    assert updated.status == "pending"


def test_tencent_delete_uses_numeric_record_id_and_only_named_domain():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        assert request.headers["x-tc-action"] == "DeleteRecord"
        return response({"RequestId": "deleted"})

    adapter_with(handler).delete_record(Zone(id="9", name="example.com"), "17")

    assert seen == [{"Domain": "example.com", "RecordId": 17}]


def test_tencent_verification_reports_auth_failure_without_exposing_credentials():
    def handler(request):
        return response({"Error": {"Code": "AuthFailure.SecretIdNotFound", "Message": "test-id test-secret invalid"}})

    status = adapter_with(handler).verify_connection()

    assert status.status == "error"
    assert "AuthFailure.SecretIdNotFound" in status.error
    assert "test-secret" not in status.error
    assert "test-id" not in status.error


def test_tencent_verification_reports_count_of_visible_zones():
    adapter = adapter_with(lambda request: response({"DomainList": [{"DomainId": 9, "Name": "example.com", "Status": "ENABLE"}]}))

    status = adapter.verify_connection()

    assert status.provider == "tencent"
    assert status.status == "active"
    assert status.zone_count == 1


def test_tencent_retries_read_throttle_once_but_never_retries_writes():
    from backend.providers.errors import ProviderAPIError

    actions = []

    def handler(request):
        actions.append(request.headers["x-tc-action"])
        if len(actions) == 1 or actions[-1] == "CreateRecord":
            return response({"Error": {"Code": "RequestLimitExceeded", "Message": "Slow down"}})
        return response({"DomainList": []})

    adapter = adapter_with(handler)
    assert adapter.list_zones() == []
    with pytest.raises(ProviderAPIError) as error:
        adapter.create_record(Zone(id="9", name="example.com"), DNSRecordDraft(type="A", name="@", content="192.0.2.1"))

    assert error.value.status_code == 429
    assert error.value.retryable is True
    assert actions == ["DescribeDomainList", "DescribeDomainList", "CreateRecord"]


def test_tencent_write_timeout_is_sanitized_and_not_retried():
    from backend.providers.errors import ProviderAPIError

    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("request Authorization test-secret", request=request)

    with pytest.raises(ProviderAPIError) as error:
        adapter_with(handler).delete_record(Zone(id="9", name="example.com"), "17")

    assert error.value.status_code == 503
    assert "test-secret" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize("ttl", [0, 604801])
def test_tencent_rejects_invalid_ttl_before_sending(ttl):
    calls = []
    adapter = adapter_with(lambda request: calls.append(request))

    with pytest.raises(ValueError, match="TTL"):
        adapter.create_record(Zone(id="9", name="example.com"), DNSRecordDraft.model_construct(type="A", name="@", content="192.0.2.1", ttl=ttl))

    assert calls == []


def test_tencent_capabilities_and_malformed_response():
    from backend.providers.errors import ProviderAPIError

    adapter = adapter_with(lambda request: httpx.Response(200, text="not json"))
    assert adapter.capabilities().implemented is True
    assert {"A", "AAAA", "CNAME", "MX", "TXT", "NS", "SRV", "CAA"} <= set(adapter.capabilities().record_types)
    with pytest.raises(ProviderAPIError, match="响应"):
        adapter.list_zones()


def test_tencent_explicit_line_change_does_not_keep_old_line_id():
    def handler(request):
        payload = json.loads(request.content)
        if request.headers["x-tc-action"] == "DescribeRecord":
            return response({"RecordInfo": {
                "Id": 17, "SubDomain": "mail", "RecordType": "MX", "Value": "old.example.com.",
                "RecordLine": "电信", "RecordLineId": "10=0", "TTL": 600, "MX": 10, "Enabled": 0,
            }})
        assert payload["RecordLine"] == "默认"
        assert "RecordLineId" not in payload
        assert payload["Status"] == "ENABLE"
        return response({"RecordId": 17})

    updated = adapter_with(handler).update_record(
        Zone(id="9", name="example.com"), "17",
        DNSRecordDraft(type="MX", name="mail", content="new.example.com.", priority=10,
                       provider_fields={"record_line": "默认", "status": "ENABLE"}),
    )

    assert updated.status == "active"
    assert "line_id" not in updated.provider_fields


@pytest.mark.parametrize("payload", [{}, {"DomainList": "invalid"}, {"DomainList": [{"DomainId": 1}]}])
def test_tencent_rejects_malformed_domain_data(payload):
    from backend.providers.errors import ProviderAPIError

    with pytest.raises(ProviderAPIError, match="响应"):
        adapter_with(lambda request: response(payload)).list_zones()


def test_tencent_rejects_malformed_error_envelope_for_delete():
    from backend.providers.errors import ProviderAPIError

    with pytest.raises(ProviderAPIError, match="响应"):
        adapter_with(lambda request: response({"Error": "invalid"})).delete_record(Zone(id="9", name="example.com"), "17")


@pytest.mark.parametrize("ttl", [1, 30, 604800])
def test_tencent_create_accepts_full_ttl_range_and_explicit_record_metadata(ttl):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return response({"RecordId": 23})

    created = adapter_with(handler).create_record(
        Zone(id="9", name="example.com"),
        DNSRecordDraft(type="A", name="@", content="192.0.2.1", ttl=ttl,
                       provider_fields={"record_line": "默认", "status": "DISABLE", "weight": 0, "remark": ""}),
    )

    assert len(calls) == 1
    assert calls[0]["TTL"] == ttl
    assert calls[0]["Status"] == "DISABLE"
    assert calls[0]["Weight"] == 0
    assert calls[0]["Remark"] == ""
    assert created.ttl == ttl
    assert created.status == "pending"


@pytest.mark.parametrize("first_failure", ["network", "http"])
def test_tencent_retries_transient_read_failures(first_failure):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            if first_failure == "network":
                raise httpx.ConnectError("test-secret", request=request)
            return httpx.Response(503, text="Unavailable")
        return response({"DomainList": []})

    assert adapter_with(handler).list_zones() == []
    assert len(requests) == 2
