from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from pydantic import ValidationError as ModelValidationError
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
from django.http import HttpResponseRedirect, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.conf import settings as django_settings
from django.contrib.sessions.models import Session
from django.db import DatabaseError
from django.middleware.csrf import get_token, rotate_token

from backend.app.godaddy_client import GoDaddyAPIError
from backend.providers.factory import AccountUnavailableError, UnsupportedProviderError
from .auth import auth_configured, auth_response, authenticate, current_user, parse_json_body, user_payload
from .account_serializers import AccountCreateSerializer, AccountRecordSerializer, AccountSummarySerializer, AccountUpdateSerializer
from .account_service import PROVIDER_METADATA
from . import services
from .serializers import RecordSerializer


def _record_payload(record):
    return record.model_dump()


def _error_response(exc: GoDaddyAPIError):
    return Response(
        {"detail": exc.message, "status_code": exc.status_code, "retryable": exc.retryable},
        status=exc.status_code,
    )


@api_view(["GET"])
def health(request):
    # 真实多账号工作区可以为空。就绪检查只验证应用依赖，不请求外部 DNS 服务。
    ready = not django_settings.APP_AUTH_REQUIRED or auth_configured()
    try:
        Session.objects.exists()
    except DatabaseError:
        ready = False
    return Response(
        {"status": "ok" if ready else "degraded", "demo_mode": django_settings.DNS_DEFAULT_DEMO_MODE, "ready": ready},
        status=200 if ready else 503,
    )


@api_view(["GET"])
def csrf_token(request):
    return auth_response({"csrf_token": get_token(request)})


@csrf_protect
def auth_login(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if not django_settings.APP_AUTH_REQUIRED:
        return auth_response(user_payload(request))
    if not auth_configured():
        return auth_response({"detail": "登录配置不完整"}, status=503)
    payload = parse_json_body(request)
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    if not authenticate(username, password):
        return auth_response({"detail": "用户名或密码错误"}, status=401)
    request.session.flush()
    rotate_token(request)
    request.session["dns_authenticated"] = True
    request.session["dns_username"] = username
    request.session["dns_display_name"] = django_settings.APP_LOGIN_DISPLAY_NAME
    request.session.set_expiry(60 * 60 * 12)
    return auth_response(user_payload(request))


def auth_me(request):
    user = current_user(request)
    if django_settings.APP_AUTH_REQUIRED and user is None:
        return auth_response({"detail": "请先登录"}, status=401)
    return auth_response(user_payload(request))


@csrf_protect
def auth_mode(request):
    if request.method != "POST":
        return auth_response({"detail": "仅支持 POST"}, status=405)
    if not django_settings.APP_AUTH_REQUIRED or not current_user(request):
        return auth_response({"detail": "登录后才能切换工作区"}, status=403)
    demo = parse_json_body(request).get("demo_mode")
    if not isinstance(demo, bool):
        return auth_response({"detail": "请指定工作区模式"}, status=400)
    if not demo and services.service.settings.godaddy_demo_mode:
        return auth_response({"detail": "需先配置正式工作区的账号加密密钥"}, status=409)
    # 保留登录状态，失效旧页面的会话和未完成的第三方授权。
    request.session.cycle_key()
    for key in ("dns_samples", "cloudflare_oauth_state", "cloudflare_oauth_redirect_uri"):
        request.session.pop(key, None)
    request.session["dns_demo"] = demo
    rotate_token(request)
    return auth_response(user_payload(request))


@csrf_protect
def auth_logout(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    request.session.flush()
    return auth_response({"authenticated": False, "user": None})


@api_view(["GET"])
def oauth_status(request):
    client_id = os.getenv("CLOUDFLARE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "").strip()
    return Response({"cloudflare": {"configured": bool(client_id and client_secret)}})


@csrf_protect
def oauth_start(request, provider: str):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if provider != "cloudflare":
        return JsonResponse({"detail": "此提供商暂不支持网页登录授权"}, status=400)
    client_id = os.getenv("CLOUDFLARE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return JsonResponse({"detail": "Cloudflare OAuth 客户端尚未配置"}, status=503)
    state = secrets.token_urlsafe(32)
    request.session["cloudflare_oauth_state"] = state
    request.session["cloudflare_oauth_redirect_uri"] = _oauth_redirect_uri(request)
    request.session["cloudflare_oauth_frontend_origin"] = _frontend_origin(request)
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": request.session["cloudflare_oauth_redirect_uri"],
        "response_type": "code",
        "scope": "dns.write zone.read offline_access",
        "state": state,
    })
    return JsonResponse({"authorization_url": f"https://dash.cloudflare.com/oauth2/auth?{query}"})


def oauth_callback(request, provider: str):
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if provider != "cloudflare":
        return JsonResponse({"detail": "此提供商暂不支持网页登录授权"}, status=400)
    state = request.GET.get("state", "")
    expected_state = request.session.pop("cloudflare_oauth_state", "")
    redirect_uri = request.session.pop("cloudflare_oauth_redirect_uri", "")
    frontend_origin = request.session.pop("cloudflare_oauth_frontend_origin", "")
    code = request.GET.get("code", "")
    if not expected_state or not secrets.compare_digest(state, expected_state) or not code:
        return JsonResponse({"detail": "Cloudflare 授权状态无效或已过期"}, status=400)

    client_id = os.getenv("CLOUDFLARE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("CLOUDFLARE_OAUTH_CLIENT_SECRET", "").strip()
    try:
        response = httpx.post(
            "https://dash.cloudflare.com/oauth2/token",
            data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri},
            auth=httpx.BasicAuth(client_id, client_secret),
            timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        access_token = payload["access_token"]
        refresh_token = payload["refresh_token"]
        expires_in = int(payload["expires_in"])
        if isinstance(payload["expires_in"], bool) or expires_in <= 0:
            raise ValueError("Cloudflare OAuth token lifetime is invalid")
        if not isinstance(access_token, str) or not access_token.strip():
            raise ValueError("Cloudflare OAuth access token is invalid")
        if not isinstance(refresh_token, str) or not refresh_token.strip():
            raise ValueError("Cloudflare OAuth refresh token is invalid")
        access_token = access_token.strip()
        refresh_token = refresh_token.strip()
        scopes = set(str(payload.get("scope", "")).split())
        if not {"dns.write", "zone.read", "offline_access"}.issubset(scopes):
            raise ValueError("Cloudflare OAuth client did not grant the required scopes")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return JsonResponse({"detail": "Cloudflare 授权失败，请检查应用配置和授权范围"}, status=400)

    from backend.app.accounts import AccountCredential

    summary = services.account_service.create_account(
        provider="cloudflare",
        display_name="Cloudflare",
        credential=AccountCredential(provider="cloudflare", values={
            "auth_mode": "oauth",
            "token": access_token,
            "refresh_token": refresh_token,
            "expires_at": str(int(time.time()) + expires_in),
        }),
    )
    return HttpResponseRedirect(f"{frontend_origin or _frontend_origin(request)}/?cloudflare_authorized={summary.id}")


def _frontend_origin(request):
    configured = os.getenv("CLOUDFLARE_OAUTH_FRONTEND_ORIGIN", "").strip()
    if configured:
        from urllib.parse import urlsplit
        parsed = urlsplit(configured)
        return f"{parsed.scheme}://{parsed.netloc}"
    origin = request.headers.get("Origin", "").rstrip("/")
    allowed = set(services.account_service.settings.cors_origin_list)
    if origin in allowed:
        return origin
    forwarded_proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    return f"{forwarded_proto}://{request.get_host()}"


def _oauth_redirect_uri(request):
    configured = os.getenv("CLOUDFLARE_OAUTH_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return f"{_frontend_origin(request)}/api/oauth/cloudflare/callback"


@api_view(["GET"])
def domains(request):
    try:
        default_account = services.account_service.default_account()
        if default_account is not None and default_account.provider == "godaddy":
            zones = services.account_service.list_zones(str(default_account.id))
            return Response([
                {
                    "domain": zone.name,
                    "status": zone.status,
                    "record_count": zone.record_count,
                }
                for zone in zones
            ])
        return Response([item.model_dump() for item in services.service.list_domains()])
    except AccountUnavailableError as exc:
        return _account_error_response(exc)
    except GoDaddyAPIError as exc:
        return _error_response(exc)


@api_view(["GET", "POST"])
def records(request, domain: str):
    default_account = services.account_service.default_account()
    if default_account is not None and default_account.provider == "godaddy":
        serializer = None
        try:
            if request.method == "POST":
                serializer = RecordSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                legacy = serializer.to_record_create()
                from backend.providers.base import DNSRecordDraft

                record = services.account_service.create_record(
                    str(default_account.id),
                    domain,
                    DNSRecordDraft(
                        type=legacy.type,
                        name=legacy.name,
                        content=legacy.data,
                        ttl=legacy.ttl,
                        priority=legacy.priority,
                    ),
                )
                return Response(
                    {
                        "id": record.id,
                        "type": record.type,
                        "name": record.name,
                        "data": record.content,
                        "ttl": record.ttl,
                        "priority": record.priority,
                        "status": record.status,
                    },
                    status=status.HTTP_201_CREATED,
                )
            return Response([
                {
                    "id": record.id,
                    "type": record.type,
                    "name": record.name,
                    "data": record.content,
                    "ttl": record.ttl,
                    "priority": record.priority,
                    "status": record.status,
                }
                for record in services.account_service.list_records(str(default_account.id), domain)
            ])
        except Exception as exc:
            if serializer is not None and hasattr(exc, "detail"):
                raise
            return _account_error_response(exc)
    if request.method == "POST":
        serializer = RecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = services.service.create_record(domain, serializer.to_record_create())
            return Response(_record_payload(record), status=status.HTTP_201_CREATED)
        except GoDaddyAPIError as exc:
            return _error_response(exc)
    try:
        return Response([_record_payload(item) for item in services.service.list_records(domain)])
    except GoDaddyAPIError as exc:
        return _error_response(exc)


@api_view(["PUT", "DELETE"])
def record_detail(request, domain: str, record_id: str):
    default_account = services.account_service.default_account()
    if default_account is not None and default_account.provider == "godaddy":
        try:
            if request.method == "DELETE":
                services.account_service.delete_record(str(default_account.id), domain, record_id)
                return Response(status=status.HTTP_204_NO_CONTENT)
            serializer = RecordSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            legacy = serializer.to_record_update()
            from backend.providers.base import DNSRecordDraft

            record = services.account_service.update_record(
                str(default_account.id),
                domain,
                record_id,
                DNSRecordDraft(
                    type=legacy.type,
                    name=legacy.name,
                    content=legacy.data,
                    ttl=legacy.ttl,
                    priority=legacy.priority,
                ),
            )
            return Response({
                "id": record.id,
                "type": record.type,
                "name": record.name,
                "data": record.content,
                "ttl": record.ttl,
                "priority": record.priority,
                "status": record.status,
            })
        except Exception as exc:
            return _account_error_response(exc)
    if request.method == "PUT":
        serializer = RecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = services.service.update_record(domain, record_id, serializer.to_record_update())
            return Response(_record_payload(record))
        except GoDaddyAPIError as exc:
            return _error_response(exc)
    try:
        services.service.delete_record(domain, record_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
    except GoDaddyAPIError as exc:
        return _error_response(exc)


@api_view(["GET"])
def activity(request):
    if services.account_service.activity():
        return Response([entry.model_dump() for entry in services.account_service.activity()])
    return Response([entry.model_dump() for entry in services.service.activity()])


def _account_error_response(exc: Exception):
    if isinstance(exc, ValidationError):
        return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, ModelValidationError):
        # Pydantic's rendered exception includes input values, which can contain
        # account secrets. Return only validation messages at this API boundary.
        messages = [error["msg"] for error in exc.errors(include_input=False, include_context=False)]
        return Response({"detail": "; ".join(messages)}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, GoDaddyAPIError):
        return Response(
            {"detail": exc.message, "status_code": exc.status_code, "retryable": exc.retryable},
            status=exc.status_code,
        )
    if isinstance(exc, UnsupportedProviderError):
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    if isinstance(exc, ValueError):
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"detail": "account operation failed"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _account_summary_response(summary):
    return Response(AccountSummarySerializer(summary.model_dump()).data)


@api_view(["GET"])
def providers(request):
    return Response(PROVIDER_METADATA)


@api_view(["GET", "POST"])
def accounts(request):
    if request.method == "GET":
        return Response(AccountSummarySerializer(
            [item.model_dump() for item in services.account_service.list_accounts()],
            many=True,
        ).data)
    serializer = AccountCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        summary = services.account_service.create_account(
            provider=serializer.validated_data["provider"],
            display_name=serializer.validated_data["display_name"],
            credential=serializer.to_credential(),
            api_base=serializer.validated_data.get("api_base"),
        )
        response = _account_summary_response(summary)
        response.status_code = status.HTTP_201_CREATED
        return response
    except Exception as exc:
        response = _account_error_response(exc)
        return response


@api_view(["PATCH", "DELETE"])
def account_detail(request, account_id: str):
    try:
        if request.method == "DELETE":
            services.account_service.delete_account(account_id)
            return Response(status=status.HTTP_204_NO_CONTENT)
        serializer = AccountUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        summary = services.account_service.update_account(
            account_id,
            display_name=serializer.validated_data.get("display_name"),
            is_enabled=serializer.validated_data.get("is_enabled"),
            credential=serializer.credential_for(
                services.account_service._get_account(account_id).provider
            ),
        )
        return _account_summary_response(summary)
    except Exception as exc:
        return _account_error_response(exc)


@api_view(["POST"])
def verify_account(request, account_id: str):
    try:
        return _account_summary_response(services.account_service.verify(account_id))
    except Exception as exc:
        return _account_error_response(exc)


@api_view(["POST"])
def set_default_account(request, account_id: str):
    try:
        return _account_summary_response(services.account_service.set_default(account_id))
    except Exception as exc:
        return _account_error_response(exc)


def _zone_payload(zone):
    return zone.model_dump()


@api_view(["GET"])
def account_zones(request, account_id: str):
    try:
        return Response([_zone_payload(zone) for zone in services.account_service.list_zones(account_id)])
    except Exception as exc:
        return _account_error_response(exc)


@api_view(["GET", "POST"])
def account_records(request, account_id: str, zone: str):
    try:
        if request.method == "GET":
            return Response([
                record.model_dump()
                for record in services.account_service.list_records(account_id, zone)
            ])
        serializer = AccountRecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = services.account_service.create_record(account_id, zone, serializer.to_draft())
        return Response(record.model_dump(), status=status.HTTP_201_CREATED)
    except Exception as exc:
        return _account_error_response(exc)


@api_view(["PUT", "DELETE"])
def account_record_detail(request, account_id: str, zone: str, record_id: str):
    try:
        if request.method == "DELETE":
            services.account_service.delete_record(account_id, zone, record_id)
            return Response(status=status.HTTP_204_NO_CONTENT)
        serializer = AccountRecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = services.account_service.update_record(account_id, zone, record_id, serializer.to_draft())
        return Response(record.model_dump())
    except Exception as exc:
        return _account_error_response(exc)
