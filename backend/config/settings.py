import base64
import os
from pathlib import Path

from corsheaders.defaults import default_headers

from backend.app.config import get_settings


BASE_DIR = Path(__file__).resolve().parents[2]
settings = get_settings()
DNS_DEFAULT_DEMO_MODE = settings.godaddy_demo_mode

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "local-development-only")
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() in {"1", "true", "yes"}
APP_AUTH_REQUIRED = os.getenv("APP_AUTH_REQUIRED", "false").lower() in {"1", "true", "yes"}
APP_LOGIN_USERNAME = os.getenv("APP_LOGIN_USERNAME", "").strip()
APP_LOGIN_PASSWORD_HASH = os.getenv("APP_LOGIN_PASSWORD_HASH", "").strip()
if not APP_LOGIN_PASSWORD_HASH:
    encoded_password_hash = os.getenv("APP_LOGIN_PASSWORD_HASH_B64", "").strip()
    if encoded_password_hash:
        try:
            APP_LOGIN_PASSWORD_HASH = base64.b64decode(encoded_password_hash, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            APP_LOGIN_PASSWORD_HASH = ""
APP_LOGIN_DISPLAY_NAME = os.getenv("APP_LOGIN_DISPLAY_NAME", "管理员").strip() or "管理员"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        "DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,backend"
    ).split(",")
    if host.strip()
]
if DEBUG and "testserver" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("testserver")
ROOT_URLCONF = "backend.config.urls"
WSGI_APPLICATION = "backend.config.wsgi.application"
ASGI_APPLICATION = "backend.config.asgi.application"

INSTALLED_APPS = [
    "django.contrib.sessions",
    "corsheaders",
    "rest_framework",
    "backend.accounts",
    "backend.dns_api",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "backend.dns_api.auth.SessionAuthenticationMiddleware",
    "django.middleware.common.CommonMiddleware",
    "backend.dns_api.auth.SessionCsrfMiddleware",
]

SESSION_COOKIE_HTTPONLY = True
COOKIE_SAMESITE = os.getenv("DJANGO_COOKIE_SAMESITE", "Lax").strip().capitalize()
if COOKIE_SAMESITE not in {"Lax", "Strict", "None"}:
    COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SAMESITE = COOKIE_SAMESITE
SESSION_COOKIE_SECURE = os.getenv("DJANGO_SESSION_COOKIE_SECURE", str(not DEBUG)).lower() in {"1", "true", "yes"}
CSRF_COOKIE_SAMESITE = COOKIE_SAMESITE
CSRF_COOKIE_SECURE = os.getenv("DJANGO_CSRF_COOKIE_SECURE", str(not DEBUG)).lower() in {"1", "true", "yes"}
if COOKIE_SAMESITE == "None":
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
SESSION_ENGINE = "django.contrib.sessions.backends.db"

if os.getenv("DJANGO_TRUST_HTTPS_PROXY", "").lower() == "true":
    # 仅在入口代理重写协议头、后端没有公网端口时启用。
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_NAME = "__Host-dns_session"
    CSRF_COOKIE_NAME = "__Host-dns_csrf"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.getenv(
            "DJANGO_DATABASE_PATH", str(BASE_DIR / "backend" / "db.sqlite3")
        ),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "zh-hans"
ROOT_URLCONF = "backend.config.urls"
STATIC_URL = "static/"
CORS_ALLOWED_ORIGINS = settings.cors_origin_list
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [*default_headers, "x-dns-mode"]
CSRF_TRUSTED_ORIGINS = settings.cors_origin_list
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "UNAUTHENTICATED_USER": None,
}
