"""演示工作区只使用模拟数据，不注册真实凭证和授权接口。"""

from django.urls import path
from rest_framework.decorators import api_view
from rest_framework.response import Response

from backend.app.godaddy_client import GoDaddyAPIError
from backend.app.service import DNSService
from backend.dns_api.serializers import RecordSerializer
from backend.dns_api.views import providers


@api_view(["GET"])
def accounts(request):
    return Response([{
        "id": "demo", "display_name": "演示 GoDaddy", "provider": "godaddy",
        "status": "active", "is_default": True, "last_verified_at": None,
        "last_error": None, "zone_count": len(DNSService.for_demo_session(request.session).list_domains()),
    }])


@api_view(["GET"])
def domains(request, scoped=False):
    items = DNSService.for_demo_session(request.session).list_domains()
    if scoped:
        return Response([
            {"id": item.domain, "name": item.domain, "status": item.status, "record_count": item.record_count}
            for item in items
        ])
    return Response([item.model_dump() for item in items])


@api_view(["GET"])
def activity(request):
    return Response([item.model_dump() for item in DNSService.for_demo_session(request.session).activity()])


@api_view(["GET", "POST", "PUT", "DELETE"])
def records(request, domain, record_id=None, scoped=False):
    service = DNSService.for_demo_session(request.session)
    if domain not in {item.domain for item in service.list_domains()}:
        return Response({"detail": "演示域名不存在"}, status=404)
    if (record_id is None) != (request.method in {"GET", "POST"}):
        return Response(status=405)

    def serialize(item):
        result = item.model_dump()
        if scoped:
            result.update(zone=domain, content=result.pop("data"), provider_fields={})
        return result

    if request.method == "GET":
        return Response([serialize(item) for item in service.list_records(domain)])
    try:
        if request.method == "DELETE":
            service.delete_record(domain, record_id)
            response = Response(status=204)
        else:
            data = request.data
            if scoped and isinstance(data, dict):
                data = {**data, "data": data.get("content")}
            serializer = RecordSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            if record_id is None:
                if len(service.list_records(domain)) >= 100:
                    return Response({"detail": "已达到演示记录上限"}, status=400)
                item = service.create_record(domain, serializer.to_record_create())
                response = Response(serialize(item), status=201)
            else:
                item = service.update_record(domain, record_id, serializer.to_record_update())
                response = Response(serialize(item))
    except GoDaddyAPIError as exc:
        return Response({"detail": exc.message}, status=exc.status_code)
    service.save_demo_session(request.session)
    return response


urlpatterns = [
    path("api/providers", providers),
    path("api/activity", activity),
    path("api/accounts", accounts),
    path("api/domains", domains),
    path("api/domains/<str:domain>/records", records),
    path("api/domains/<str:domain>/records/<str:record_id>", records),
    path("api/accounts/demo/zones", domains, {"scoped": True}),
    path("api/accounts/demo/zones/<str:domain>/records", records, {"scoped": True}),
    path("api/accounts/demo/zones/<str:domain>/records/<str:record_id>", records, {"scoped": True}),
]
