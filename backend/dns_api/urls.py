from django.urls import path

from . import views


urlpatterns = [
    path("health", views.health),
    path("csrf", views.csrf_token),
    path("auth/login", views.auth_login),
    path("auth/me", views.auth_me),
    path("auth/mode", views.auth_mode),
    path("auth/logout", views.auth_logout),
    path("oauth/status", views.oauth_status),
    path("oauth/<str:provider>/start", views.oauth_start),
    path("oauth/<str:provider>/callback", views.oauth_callback),
    path("domains", views.domains),
    path("domains/<str:domain>/records", views.records),
    path("domains/<str:domain>/records/<str:record_id>", views.record_detail),
    path("activity", views.activity),
    path("providers", views.providers),
    path("accounts", views.accounts),
    path("accounts/<str:account_id>", views.account_detail),
    path("accounts/<str:account_id>/verify", views.verify_account),
    path("accounts/<str:account_id>/set-default", views.set_default_account),
    path("accounts/<str:account_id>/zones", views.account_zones),
    path("accounts/<str:account_id>/zones/<str:zone>/records", views.account_records),
    path("accounts/<str:account_id>/zones/<str:zone>/records/<str:record_id>", views.account_record_detail),
]
