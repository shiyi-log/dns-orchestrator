from __future__ import annotations

import json
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.http import JsonResponse
from django.middleware.csrf import CsrfViewMiddleware


AUTH_EXEMPT_PATHS = {
    "/api/health",
    "/api/csrf",
    "/api/auth/login",
    "/api/auth/me",
    "/api/auth/logout",
}


def current_user(request) -> dict[str, str] | None:
    """返回当前会话中的登录用户。"""
    if not request.session.get("dns_authenticated"):
        return None
    return {
        "username": str(request.session.get("dns_username", "")),
        "display_name": str(request.session.get("dns_display_name", "")),
    }


def auth_configured() -> bool:
    """确认启用登录时所需的用户名和密码哈希已经配置。"""
    return bool(settings.APP_LOGIN_USERNAME and settings.APP_LOGIN_PASSWORD_HASH)


def is_demo(request) -> bool:
    if not settings.APP_AUTH_REQUIRED:
        return settings.DNS_DEFAULT_DEMO_MODE
    return request.session.get("dns_demo", settings.DNS_DEFAULT_DEMO_MODE)


def user_payload(request) -> dict[str, Any]:
    user = current_user(request)
    # 未启用登录的本地演示模式视为已通过访问控制，避免前端出现无意义的登录页。
    if user is None and not settings.APP_AUTH_REQUIRED:
        user = {"username": "local", "display_name": "本地工作区"}
    return {
        "authenticated": user is not None, "user": user,
        "demo_mode": is_demo(request), "login_required": settings.APP_AUTH_REQUIRED,
    }


def auth_response(payload: dict[str, Any], status: int = 200) -> JsonResponse:
    response = JsonResponse(payload, status=status)
    response["Cache-Control"] = "no-store"
    return response


def parse_json_body(request) -> dict[str, Any]:
    try:
        value = json.loads(request.body or b"{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def authenticate(username: str, password: str) -> bool:
    if not auth_configured() or username != settings.APP_LOGIN_USERNAME:
        return False
    return check_password(password, settings.APP_LOGIN_PASSWORD_HASH)


class SessionCsrfMiddleware(CsrfViewMiddleware):
    """自定义会话不走 DRF 的用户认证，业务写请求也要校验 CSRF。"""

    def process_view(self, request, callback, callback_args, callback_kwargs):
        if settings.APP_AUTH_REQUIRED and request.path.startswith("/api/"):
            # DRF 默认豁免普通视图检查，此处统一使用 Django 的来源与令牌校验。
            callback = None
        return super().process_view(request, callback, callback_args, callback_kwargs)


class SessionAuthenticationMiddleware:
    """在生产模式下保护 API，同时保留健康检查和登录入口。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            settings.APP_AUTH_REQUIRED
            and request.path.startswith("/api/")
            and request.path not in AUTH_EXEMPT_PATHS
            and request.method != "OPTIONS"
        ):
            if not auth_configured():
                return auth_response({"detail": "登录配置不完整"}, status=503)
            if current_user(request) is None:
                return auth_response({"detail": "请先登录", "code": "login_required"}, status=401)
        if request.path.startswith("/api/") and request.path not in AUTH_EXEMPT_PATHS | {"/api/auth/mode"}:
            demo = is_demo(request)
            requested = request.headers.get("X-DNS-Mode")
            if requested is not None and requested != ("demo" if demo else "real"):
                return auth_response({"detail": "工作区已切换，请刷新页面后再操作"}, status=409)
            if demo:
                # 只匹配模拟接口，未知路径、真实账号及 OAuth 请求均不能转到正式视图。
                request.urlconf = "backend.dns_api.demo_urls"
        return self.get_response(request)
