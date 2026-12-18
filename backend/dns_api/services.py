from dataclasses import replace

from backend.app.config import get_settings
from backend.app.service import DNSService
from .account_service import AccountService


# 演示使用单独的会话数据。切换时不修改其他用户正在使用的服务实例。
_settings = get_settings()
if _settings.godaddy_demo_mode and _settings.account_encryption_key:
    _settings = replace(_settings, godaddy_demo_mode=False, godaddy_pat=None)
service = DNSService(_settings)
account_service = AccountService(_settings)


def configure_account_service(settings):
    global account_service
    account_service = AccountService(settings)
    return account_service
