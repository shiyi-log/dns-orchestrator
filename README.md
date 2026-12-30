# 解析中枢 / DNS Orchestrator

[![CI](https://github.com/shiyi-log/dns-orchestrator/actions/workflows/ci.yml/badge.svg)](https://github.com/shiyi-log/dns-orchestrator/actions/workflows/ci.yml)

解析中枢是一个使用 Django、Django REST Framework、React 和 Vite 构建的多账号、多提供商 DNS 可视化管理台，已接入 GoDaddy、Cloudflare、阿里云 DNS 和腾讯云 DNSPod。

当前版本聚焦 DNS 记录管理：

- 查看已接入 DNS 提供商账户中的域名和 DNS 记录；
- 新增、修改、删除 A、AAAA、CNAME、MX、TXT、NS、SRV、CAA 记录；
- 表格优先的解析管理界面；
- 展开式导航和当前域名上下文；
- 提交前预览、成功提示、错误状态和本地操作记录；
- GoDaddy 演示模式提供确定性的本地域名和记录；
- 四个平台均支持多账号管理、连接验证、域名和记录分页读取、记录增删改、默认账号切换及加密凭证存储。

## 快速启动

项目支持 Python 3.11 至 3.13，使用 `uv` 管理 Python 环境。Docker 镜像使用 Python 3.12，前端构建使用 Node.js 24。原先使用 Python 3.9 或 3.10 的开发环境，请先切换到受支持的版本，再运行 `uv sync --locked`。

```bash
uv sync --locked
cp .env.example .env

# 首次启用账号管理时，为 ACCOUNT_ENCRYPTION_KEY 设置一个稳定的 Fernet 密钥或高熵秘密。
ACCOUNT_ENCRYPTION_KEY=[REDACTED_SECRET]

uv run python backend/manage.py check
uv run python backend/manage.py migrate
uv run python backend/manage.py runserver 127.0.0.1:8000
```

另开一个终端启动前端：

```bash
cd frontend
npm ci
npm run dev
```

打开 `http://localhost:5173`。默认 GoDaddy 演示账号会显示 `example.com` 和示例解析记录，不需要外部 Provider 凭证。`GODADDY_DEMO_MODE` 仅控制 GoDaddy；添加 Cloudflare、阿里云或腾讯云账号后会调用相应平台的真实 API。

将前端与 API 配置为不同源时，可在前端构建环境设置 `VITE_API_BASE_URL`，例如 `http://localhost:8000/api`，并在后端 `.env` 的 `CORS_ORIGINS` 中列出完整的前端源。后端会为这些源启用带凭证 CORS、CSRF 信任及 `X-DNS-Mode` 预检头。若前端和 API 属于不同站点，需通过 HTTPS 部署并设置 `DJANGO_COOKIE_SAMESITE=None`，该设置会强制启用安全 Cookie。

如果本机 npm 缓存权限异常，可以指定一个临时缓存目录：

```bash
npm_config_cache=/tmp/dns-orchestrator-npm-cache npm ci
```

## Docker 部署

Docker Compose 会构建 Django/Gunicorn 后端和 Nginx 前端容器。默认入口为 `http://localhost:8088`，API 由 Nginx 通过 `/api` 转发到后端；后端不映射到宿主机端口。SQLite 数据保存在命名卷中，容器重建不会清除账号和数据。

首次启动前，在项目根目录创建 `.env`，设置持久的 Django 密钥和账号凭证加密密钥：

```dotenv
DJANGO_SECRET_KEY=替换为稳定的高熵随机值
ACCOUNT_ENCRYPTION_KEY=替换为稳定的Fernet密钥
DJANGO_DEBUG=false
GODADDY_DEMO_MODE=false
APP_AUTH_REQUIRED=true
APP_LOGIN_USERNAME=admin
APP_LOGIN_PASSWORD_HASH_B64=替换为下方生成的密码哈希
```

可使用本地 Python 环境生成密钥：

```bash
uv run python -c 'from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())'
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
uv run python backend/manage.py shell -c 'import base64, getpass; from django.contrib.auth.hashers import make_password; print(base64.b64encode(make_password(getpass.getpass()).encode()).decode())'
```

请将 `.env` 保存在安全位置并备份 `ACCOUNT_ENCRYPTION_KEY`。应用会用它解密数据库内已保存的提供商凭证；更换密钥前必须先完成凭证迁移，否则原凭证将无法解密。然后构建并启动：

```bash
docker compose up -d --build
docker compose ps
```

默认只绑定本机回环地址。可在 `.env` 中设置 `DNS_PORT=8080`，将入口改为 `http://localhost:8080`。生产 Compose 部署应设置 `APP_AUTH_REQUIRED=true`、`APP_LOGIN_USERNAME` 和由 Django `make_password` 生成后再进行 Base64 编码的 `APP_LOGIN_PASSWORD_HASH_B64`。登录使用 Django 会话 Cookie 与 CSRF 保护，健康检查和登录入口保持公开。需要从公网访问时，应先通过 HTTPS 反向代理接入，不要直接暴露 Compose 入口。

在「账号管理」中选择「进入演示模式」，顶部会出现「退出演示模式」。演示记录保存在本次会话中，退出会清空模拟改动、保留登录并回到正式账号管理。免登录演示站点只能退出到提示页或重新进入演示。正式模式允许从空工作区开始，使用「添加账号」接入提供商，无需全局 GoDaddy PAT。已有演示库切换正式部署时，请备份后为 `DNS_DATA_VOLUME` 指定独立的新卷，升级时保持该值不变。

已有 Caddy 的服务器可使用 [共享入口示例](docker/Caddyfile.example)。创建外部网络 `dns-orchestrator-edge`，仅将 Caddy 和前端加入该网络。在 `.env` 设置 `COMPOSE_FILE=docker-compose.yml:docker/compose.edge.yml`、`DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,backend,你的域名`、`DJANGO_TRUST_HTTPS_PROXY=true` 和两个安全 Cookie 开关。将示例域名替换为实际地址，校验后重载 Caddy。启用后请从 HTTPS 域名登录。

从 v0.2.2 起，组织仓库发布的镜像包含管理台登录和工作区切换功能。在 `.env` 中设置镜像前缀和版本后，可直接使用预构建镜像。

```dotenv
DNS_IMAGE_PREFIX=ghcr.io/shiyi-work/dns-orchestrator
DNS_VERSION=0.2.3
```

```bash
docker compose pull
docker compose up -d --no-build
```

GitHub Container Registry 中新建的镜像包默认可能为私有。若包尚未设为公开，请先用具备 `read:packages` 权限的个人访问令牌登录：

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u GITHUB_USER --password-stdin
```

镜像包括 `${DNS_IMAGE_PREFIX}-backend:${DNS_VERSION}` 和 `${DNS_IMAGE_PREFIX}-frontend:${DNS_VERSION}`，发布支持 `linux/amd64` 与 `linux/arm64`。升级时先备份 SQLite 命名卷，并保持原有 `DJANGO_SECRET_KEY` 与 `ACCOUNT_ENCRYPTION_KEY` 不变。

## 配置提供商账号

在「账号管理」中选择「添加账号」，选择提供商并填写凭证，保存后执行连接验证。验证会读取可访问的域名；需要编辑 DNS 时，凭证还必须具备记录写入权限。首次启动前应设置稳定的 `ACCOUNT_ENCRYPTION_KEY`，并保留该密钥以便后续解密已保存的凭证。凭证由后端加密保存，账号列表不会返回凭证明文。

| 提供商 | 凭证字段 | 权限要求 |
| --- | --- | --- |
| GoDaddy | `token`：PAT | 域名读取和 DNS 更新权限；兼容 `.env` 中的 `GODADDY_PAT`。 |
| Cloudflare | `token`：API Token；`account_id`：可选，用于按账户筛选域名 | `Zone → Zone → Read`，以及 `Zone → DNS → Read` / `Edit`。DNS `Edit` 包含读取和列表操作。Token 的资源范围需包含要管理的域名。 |
| 阿里云 DNS | `access_key_id`、`access_key_secret`：RAM 用户的 AccessKey | 查询可使用 `AliyunDNSReadOnlyAccess`；管理记录可使用 `AliyunDNSFullAccess`，或仅授权所需 DNS API 的自定义策略。 |
| 腾讯云 DNSPod | `secret_id`、`secret_key`：腾讯云 API 密钥 | 查询可使用 `QcloudDNSPodReadOnlyAccess`；管理记录可使用 `QcloudDNSPodFullAccess`，也可通过 CAM 策略限制域名和操作。此处使用腾讯云密钥，不使用旧版 DNSPod `login_token`。 |

Cloudflare 支持 OAuth 登录授权。在 Cloudflare 中创建一个 OAuth 客户端，设置回调地址 `http://localhost:5173/api/oauth/cloudflare/callback`，启用授权码和刷新令牌，并为 DNS 管理配置 `dns.write`、`zone.read` 与 `offline_access` scope。将 Client ID、Client Secret 和完全匹配的回调 URL 配置到 `.env` 的 `CLOUDFLARE_OAUTH_CLIENT_ID`、`CLOUDFLARE_OAUTH_CLIENT_SECRET` 和 `CLOUDFLARE_OAUTH_REDIRECT_URI`。账号管理页的「连接 Cloudflare」和添加 Cloudflare 抽屉中的授权按钮随后会可用。OAuth access token 和 refresh token 加密保存在本地数据库，访问令牌到期时由后端刷新。前后端不同源时，将 `CLOUDFLARE_OAUTH_REDIRECT_URI` 设置为 API 源的回调地址，并将 `CLOUDFLARE_OAUTH_FRONTEND_ORIGIN` 设置为前端完整源，授权完成后会返回前端管理台。自建部署需把回调地址替换为实际站点源下的 `/api/oauth/cloudflare/callback`，并在 Cloudflare OAuth 客户端使用完全相同的地址。HTTPS 部署时设置 `DJANGO_SESSION_COOKIE_SECURE=true` 与 `DJANGO_CSRF_COOKIE_SECURE=true`；Compose 默认本机 HTTP 部署将两者设为 `false`。

GoDaddy DNS API 当前仍需手动生成并粘贴 PAT。阿里云 DNS OpenAPI 和腾讯云 DNSPod 当前保留 AccessKey 或 API 密钥接入方式。

阿里云适配器使用 `DescribeDomains`、`DescribeDomainRecords`、`DescribeDomainRecordInfo` 查询域名和记录，使用 `AddDomainRecord`、`UpdateDomainRecord`、`DeleteDomainRecord` 管理记录。腾讯云适配器使用 `DescribeDomainList`、`DescribeRecordList`、`DescribeRecord`、`CreateRecord`、`ModifyRecord`、`DeleteRecord`。配置自定义权限策略时应包含实际需要的动作；阿里云更新和删除记录前还需要读取记录详情，以核对记录所属域名。

默认请求地址分别为 Cloudflare `https://api.cloudflare.com/client/v4`、阿里云 `https://alidns.aliyuncs.com`（API 版本 `2015-01-09`）和腾讯云 `https://dnspod.tencentcloudapi.com`（API 版本 `2021-03-23`）。阿里云使用 HMAC-SHA1 请求签名，腾讯云使用 TC3-HMAC-SHA256 签名。

有关凭证和权限配置，参见 [Cloudflare API Token 指南](https://developers.cloudflare.com/fundamentals/api/get-started/create-token/)、[Cloudflare 域名查询权限](https://developers.cloudflare.com/api/resources/zones/methods/list/)、[阿里云 RAM 支持的服务和系统策略](https://www.alibabacloud.com/help/tc/ram/product-overview/services-that-work-with-ram)、[腾讯云 DNSPod 预设 CAM 策略](https://intl.cloud.tencent.com/ko/document/product/1295/76991)和[域名级 CAM 权限管理教程](https://cloud.tencent.com/document/product/302/105699)。

## 记录填写说明

- 主机记录使用 `@` 表示根域名，使用 `www` 等名称表示子域名。
- MX 的记录值填写邮件服务器域名，优先级在单独字段中填写。
- SRV 的记录值使用 `优先级 权重 端口 目标` 格式，例如 `10 5 443 target.example.com.`，主机记录可填写 `_sip._tcp`。
- CAA 的记录值使用 `标记 标签 "值"` 格式，例如 `0 issue "letsencrypt.org"`。
- Cloudflare 的 TTL `1` 表示自动，普通 TTL 支持 `60–86400` 秒；腾讯云支持 `1–604800` 秒，具体最小值取决于域名套餐；GoDaddy 和阿里云使用至少 `60` 秒的 TTL。套餐、记录类型和平台规则可能进一步限制可选范围。
- 编辑记录时保留现有提供商设置，例如 Cloudflare 代理状态、阿里云解析线路和腾讯云 DNSPod 线路。界面展示的能力以当前提供商为准。

读取请求遇到临时网络、限流或服务错误时最多重试一次；创建、修改和删除请求不自动重放，以避免重复写入。

## 接入真实 GoDaddy API

在 `.env` 中设置：

```dotenv
GODADDY_DEMO_MODE=false
GODADDY_PAT=[REDACTED_SECRET]
GODADDY_API_BASE=https://api.godaddy.com
```

PAT 应只保存于后端环境。前端不会读取或打包 `GODADDY_PAT`。

当前客户端使用 GoDaddy Domains v3 DNS 接口：

```text
GET    /v3/domains/zones/{zone}/dns-records
POST   /v3/domains/zones/{zone}/dns-records
PUT    /v3/domains/zones/{zone}/dns-records/{recordId}
DELETE /v3/domains/zones/{zone}/dns-records/{recordId}
```

真实 API 模式需要为 PAT 配置域名读取和 DNS 更新权限。GoDaddy 的新增记录请求不是幂等操作，项目不会自动重试写请求；读取请求遇到临时错误最多重试一次。

## 项目接口

完整的请求字段、响应结构、认证流程和 curl 示例参见 [API 文档](docs/API.md)。

```text
GET    /api/health
GET    /api/domains
GET    /api/domains/{domain}/records
POST   /api/domains/{domain}/records
PUT    /api/domains/{domain}/records/{record_id}
DELETE /api/domains/{domain}/records/{record_id}
GET    /api/activity

# 多账号和提供商
GET    /api/providers
GET    /api/accounts
POST   /api/accounts
PATCH  /api/accounts/{account_id}
DELETE /api/accounts/{account_id}
POST   /api/accounts/{account_id}/verify
POST   /api/accounts/{account_id}/set-default
GET    /api/accounts/{account_id}/zones
GET    /api/accounts/{account_id}/zones/{zone}/records
POST   /api/accounts/{account_id}/zones/{zone}/records
PUT    /api/accounts/{account_id}/zones/{zone}/records/{record_id}
DELETE /api/accounts/{account_id}/zones/{zone}/records/{record_id}
```

## 目录结构

```text
backend/
  app/                  # Provider 客户端、数据结构和演示数据
  accounts/             # Workspace、ProviderAccount、迁移和凭证仓储
  config/               # Django 配置、URL、WSGI/ASGI
  providers/            # 统一适配器及 GoDaddy、Cloudflare、阿里云、腾讯云实现
  dns_api/              # Django REST Framework API
  manage.py
frontend/
  src/                  # React 页面、表格、侧边栏和编辑抽屉
docs/
  superpowers/specs/    # 设计说明
  superpowers/plans/    # 实现计划
  project-ledger.md     # 追加式项目台账
tests/                  # 后端单元和 API 测试
```

## 测试和构建

```bash
uv run pytest tests -q
uv run python backend/manage.py check
uv run python backend/manage.py makemigrations --check --dry-run
uv run python backend/manage.py migrate --check
npm test --prefix frontend
npm run build --prefix frontend
```

当前自动化验证覆盖本地演示模式、四个平台的模拟 HTTP 响应、阿里云和腾讯云请求签名、分页、错误处理以及记录增删改。没有配置真实平台凭证时，这些测试不代表真实账号和生产域名已经验收；本次实现验证未修改生产 DNS 记录。

GitHub Actions CI 会在 pull request、`main` 分支推送和手动 dispatch 时运行 Django 检查与迁移检查、后端 pytest、前端单元测试与构建，并验证 Docker 镜像启动后的 API 和 SPA 响应。Python 3.11、3.12 和 3.13、Node.js 24 和锁定依赖均纳入检查。

### 发布流程

`.github/workflows/release.yml` 是 GitHub Release CD 流程。新版本需在 `pyproject.toml`、`uv.lock`、`frontend/package.json` 和 `frontend/package-lock.json` 中同步版本号，并将标签指向该版本对应的提交。标签格式为 `vMAJOR.MINOR.PATCH`，且必须与 Python 项目版本完全一致，例如版本 `0.2.0` 对应标签 `v0.2.0`。

向组织仓库 `shiyi-work/dns-orchestrator` 推送新版本标签后，CD 先运行完整 CI，通过后构建并推送 `linux/amd64`、`linux/arm64` 的后端和前端 GHCR 镜像，再发布包含源码、`frontend/dist` 和 SHA-256 校验文件的 GitHub Release。发布完成后，将主分支、同一标签对象和原始 Release 附件依次同步到个人仓库 `shiyi-log/dns-orchestrator`。个人仓库收到标签时跳过重复构建，仍可手动指定标签补发。发布流程不会部署到生产服务器或写入 DNS。

`CHANGELOG.md` 记录面向用户的版本变化。真实 DNS 提供商的凭证、权限和实际域名操作仍需在各平台完成独立验收；自动化测试使用模拟 API，不代表真实账号或生产域名已验收。

## 参考

- [重装系统准备与恢复](docs/REINSTALL_PREP.md)
- [GoDaddy API 文档](https://developer.godaddy.com/en/docs/api-users)
- [GoDaddy DNS 管理文档](https://developer.godaddy.com/en/docs/api-users/domains/manage/dns)
- [Cloudflare DNS API](https://developers.cloudflare.com/api/resources/dns/subresources/records/methods/create/)
- [阿里云 DNS API 概览](https://help.aliyun.com/en/dns/api-alidns-2015-01-09-overview)
- [腾讯云 DNSPod API 文档](https://cloud.tencent.com/document/product/1427)
