# DNS Orchestrator API

本文档描述 DNS Orchestrator 当前实现的 REST API。

## 地址

本文以 `https://dns.example.com/api` 为示例根地址。使用时请替换为实际部署的 API 根地址，并将示例用户名 `example-user` 替换为自己的用户名。

本机 Docker 入口通常是 `http://127.0.0.1:8089/api`。如果前后端使用不同地址，请把 API 根地址替换为实际的 `VITE_API_BASE_URL`。

所有路径都相对于 API 根地址。例如，`/health` 在示例中对应 `https://dns.example.com/api/health`。

## 认证和请求约定

以下认证流程以启用登录的部署（`APP_AUTH_REQUIRED=true`）为例，使用 Django 会话 Cookie 认证。登录后，客户端必须保存响应中的会话 Cookie，并在后续请求中继续发送。

除健康检查、CSRF、登录、查询当前会话和退出登录外，启用登录后，其他业务接口均需要有效的登录会话。未登录时返回 `401`。

### CSRF

所有 `POST`、`PATCH`、`PUT` 和 `DELETE` 请求都要带 CSRF 令牌。

1. `GET /csrf` 获取令牌。
2. 保存响应中的 `csrf_token`，以及响应设置的 CSRF Cookie。
3. 将令牌放入 `X-CSRFToken` 请求头。
4. 登录和后续写请求保留会话 Cookie。

成功登录和切换工作区会轮换 CSRF 令牌。完成这些操作后，下一次写请求前应重新调用 `GET /csrf` 获取新令牌。

浏览器客户端还应发送正确的 `Origin` 或 `Referer`，服务器会按 Django CSRF 规则校验来源。

### 工作区模式

建议业务请求带上 `X-DNS-Mode` 请求头，值为 `real` 或 `demo`。省略时服务端按当前工作区处理。传入值与当前工作区不一致时返回 `409`，请重新查询会话并确认目标工作区后再操作。

登录、退出登录、切换工作区和 OAuth 启动请求由客户端按 CSRF 规则处理。凭证字段只用于请求，不会出现在账号响应中。

## 响应状态码

| 状态码 | 含义 |
| --- | --- |
| `200` | 请求成功 |
| `201` | 资源创建成功 |
| `204` | 删除成功，没有响应体 |
| `400` | 请求字段无效或业务参数错误 |
| `401` | 未登录，或提供商鉴权失败 |
| `403` | CSRF、来源或权限检查失败 |
| `404` | 提供商 API 返回资源不存在 |
| `409` | 工作区冲突或提供商不支持该操作 |
| `503` | 服务未就绪或 OAuth 配置不完整 |

业务错误通常返回以下格式。

```json
{
  "detail": "错误说明"
}
```

提供商请求失败时可能包含额外字段。

```json
{
  "detail": "提供商错误说明",
  "status_code": 403,
  "retryable": false
}
```

访问需要登录的业务接口时，未登录请求会收到以下响应。

```json
{
  "detail": "请先登录",
  "code": "login_required"
}
```

账号或 Zone 路径参数在服务端找不到时，当前实现通常返回 `400` 和 `detail`。提供商本身返回的资源不存在错误会保留提供商的 `404` 状态。

## 登录和会话

### 获取 CSRF 令牌

```http
GET /csrf
```

响应示例。

```json
{
  "csrf_token": "<csrf-token>"
}
```

### 登录

```http
POST /auth/login
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "username": "example-user",
  "password": "<password>"
}
```

成功响应。

```json
{
  "authenticated": true,
  "user": {
    "username": "example-user",
    "display_name": "DNS 管理员"
  },
  "demo_mode": false,
  "login_required": true
}
```

用户名或密码错误时返回 `401`。

### 查询当前会话

```http
GET /auth/me
```

已登录时响应结构与登录成功响应相同。启用登录后，未登录时返回 `401` 和 `{"detail":"请先登录"}`。

### 切换工作区

```http
POST /auth/mode
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "demo_mode": false
}
```

响应结构与登录成功响应相同。只有已登录用户可以切换工作区。

### 退出登录

```http
POST /auth/logout
X-CSRFToken: <csrf-token>
```

成功响应。

```json
{
  "authenticated": false,
  "user": null
}
```

## 健康检查

```http
GET /health
```

成功响应。

```json
{
  "status": "ok",
  "demo_mode": false,
  "ready": true
}
```

`ready` 为 `false` 时，接口返回 `503`。

## 提供商

### 列出提供商

```http
GET /providers
```

响应示例。

```json
[
  {
    "id": "godaddy",
    "name": "GoDaddy",
    "implemented": true,
    "credential_fields": ["token"]
  },
  {
    "id": "cloudflare",
    "name": "Cloudflare",
    "implemented": true,
    "credential_fields": ["token", "account_id"],
    "optional_credential_fields": ["account_id"]
  },
  {
    "id": "aliyun",
    "name": "阿里云 DNS",
    "implemented": true,
    "credential_fields": ["access_key_id", "access_key_secret"]
  },
  {
    "id": "tencent",
    "name": "腾讯云 DNS",
    "implemented": true,
    "credential_fields": ["secret_id", "secret_key"]
  }
]
```

账号凭证字段如下。

| 提供商 | 必填字段 | 可选字段 |
| --- | --- | --- |
| GoDaddy | `token` | 无 |
| Cloudflare | `token` | `account_id` |
| 阿里云 DNS | `access_key_id`、`access_key_secret` | 无 |
| 腾讯云 DNS | `secret_id`、`secret_key` | 无 |

## 账号管理

### 账号响应对象

账号列表和账号写入接口返回以下字段。

```json
{
  "id": "<account-id>",
  "provider": "godaddy",
  "display_name": "主 GoDaddy",
  "status": "active",
  "is_default": true,
  "zone_count": 2,
  "last_verified_at": "2026-12-18T18:50:00+00:00",
  "last_error": null
}
```

`status` 可为 `unknown`、`active`、`error` 或 `disabled`。响应不会返回凭证明文或加密后的凭证。

### 列出账号

```http
GET /accounts
```

响应是账号响应对象数组。

### 添加账号

```http
POST /accounts
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "provider": "godaddy",
  "display_name": "主 GoDaddy",
  "credential": {
    "token": "<provider-token>"
  },
  "api_base": "https://api.godaddy.com"
}
```

`api_base` 可省略。成功返回 `201` 和账号响应对象。

### 更新账号

```http
PATCH /accounts/<account-id>
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "display_name": "新的显示名称",
  "is_enabled": true,
  "credential": {
    "token": "<new-provider-token>"
  }
}
```

所有字段都是可选的。替换凭证后账号状态会回到 `unknown`，需要再次验证。

### 删除账号

```http
DELETE /accounts/<account-id>
X-CSRFToken: <csrf-token>
```

成功返回 `204`。如果删除默认账号，系统会把剩余账号中的一个设为默认账号。

### 验证账号

```http
POST /accounts/<account-id>/verify
X-CSRFToken: <csrf-token>
```

验证会读取提供商可访问的 Zone，并更新账号的状态、Zone 数量和验证时间。

### 设置默认账号

```http
POST /accounts/<account-id>/set-default
X-CSRFToken: <csrf-token>
```

成功返回更新后的账号响应对象。

## Zone

### Zone 响应对象

```json
{
  "id": "<zone-id>",
  "name": "example.com",
  "status": "active",
  "record_count": 12,
  "provider_fields": {}
}
```

`provider_fields` 保留提供商特有的只读字段。客户端应在更新记录时保留需要继续使用的提供商字段。

### 列出账号的 Zone

```http
GET /accounts/<account-id>/zones
```

响应是 Zone 对象数组。

## DNS 记录

### 账号范围记录对象

账号范围接口使用 `content` 表示记录值。

```json
{
  "id": "<record-id>",
  "zone": "example.com",
  "type": "A",
  "name": "www",
  "content": "192.0.2.10",
  "ttl": 600,
  "priority": null,
  "status": "active",
  "provider_fields": {}
}
```

支持的记录类型是 `A`、`AAAA`、`CNAME`、`MX`、`TXT`、`NS`、`SRV` 和 `CAA`。

### 列出记录

```http
GET /accounts/<account-id>/zones/<zone>/records
```

`zone` 需要进行 URL 编码，例如 `example.com`。

### 创建记录

```http
POST /accounts/<account-id>/zones/<zone>/records
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "type": "A",
  "name": "www",
  "content": "192.0.2.10",
  "ttl": 600,
  "priority": null,
  "provider_fields": {}
}
```

`type`、`name` 和 `content` 必填。`ttl` 默认为 `600` 秒，账号范围接口的校验下限为 `1` 秒，具体取值还受提供商限制。`priority` 和 `provider_fields` 可省略。

成功返回 `201` 和记录对象。

### 更新记录

```http
PUT /accounts/<account-id>/zones/<zone>/records/<record-id>
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "type": "A",
  "name": "www",
  "content": "192.0.2.20",
  "ttl": 600,
  "provider_fields": {}
}
```

更新请求使用完整记录草稿。需要保留的提供商特有字段应继续放在 `provider_fields` 中。

### 删除记录

```http
DELETE /accounts/<account-id>/zones/<zone>/records/<record-id>
X-CSRFToken: <csrf-token>
```

成功返回 `204`。

## 旧版兼容接口

旧版接口用 `data` 表示记录值。默认账号是 GoDaddy 时使用该账号，否则调用旧版 DNS 服务。新客户端优先使用账号范围接口。

### 列出域名

```http
GET /domains
```

响应示例。

```json
[
  {
    "domain": "example.com",
    "status": "active",
    "record_count": 12
  }
]
```

### 列出记录

```http
GET /domains/<domain>/records
```

旧版记录对象示例。

```json
{
  "id": "<record-id>",
  "type": "A",
  "name": "www",
  "data": "192.0.2.10",
  "ttl": 600,
  "priority": null,
  "status": "active"
}
```

### 创建记录

```http
POST /domains/<domain>/records
Content-Type: application/json
X-CSRFToken: <csrf-token>

{
  "type": "MX",
  "name": "@",
  "data": "mail.example.com",
  "ttl": 600,
  "priority": 10
}
```

旧版记录请求可填写以下字段。通过默认 GoDaddy 账号转发时，仅传递 `type`、`name`、`data`、`ttl` 和 `priority`，其中 `data` 映射为 `content`。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `type` | string | `A`、`AAAA`、`CNAME`、`MX`、`TXT`、`NS`、`SRV` 或 `CAA` |
| `name` | string | 主机记录，根域名通常使用 `@` |
| `data` | string | 记录值 |
| `ttl` | integer | 默认 `600`，最小 `60` |
| `priority` | integer/null | MX 等记录使用 |
| `weight` | integer/null | SRV 等记录使用 |
| `port` | integer/null | SRV 记录使用 |
| `service` | string/null | SRV 服务字段 |
| `protocol` | string/null | SRV 协议字段 |
| `flags` | integer/null | CAA 标记 |
| `tag` | string/null | CAA 标签 |

### 更新和删除记录

```http
PUT /domains/<domain>/records/<record-id>
DELETE /domains/<domain>/records/<record-id>
```

`PUT` 使用与创建相同的记录字段。`DELETE` 成功返回 `204`。

## 活动记录

```http
GET /activity
```

响应示例。

```json
[
  {
    "id": "account-create-record-123",
    "action": "create",
    "domain": "example.com",
    "record_id": "123",
    "summary": "新增 A www → 192.0.2.10",
    "status": "success",
    "created_at": "2026-12-18T18:50:00+00:00"
  }
]
```

`action` 可为 `create`、`update` 或 `delete`。当前活动记录保存在应用进程内，不能作为长期审计存储。

## Cloudflare OAuth

以下 OAuth 接口适用于正式工作区。回调需要保留发起授权时的会话。

### 查询 OAuth 配置状态

```http
GET /oauth/status
```

响应示例。

```json
{
  "cloudflare": {
    "configured": true
  }
}
```

### 获取授权地址

```http
POST /oauth/cloudflare/start
X-CSRFToken: <csrf-token>
```

响应示例。

```json
{
  "authorization_url": "https://dash.cloudflare.com/oauth2/auth?..."
}
```

客户端应把用户跳转到 `authorization_url`。授权范围由服务端固定为 `dns.write zone.read offline_access`。

### OAuth 回调

```http
GET /oauth/cloudflare/callback?code=<authorization-code>&state=<state>
```

回调会验证 `state`，向 Cloudflare 换取访问令牌和刷新令牌，并加密保存到新建的 Cloudflare 账号。成功后重定向回管理台，失败返回 `400`。

## curl 示例

以下命令分步演示同源 HTTPS 登录和读取账号。先替换示例根地址，再将第一步响应中的 `csrf_token` 用于登录请求。示例用户名、密码和令牌均为占位符。实际使用时请通过安全的本地输入提供凭证，避免写入脚本、命令历史或仓库。

```bash
API_BASE='https://dns.example.com/api'
COOKIE_JAR=$(mktemp)

curl -c "$COOKIE_JAR" -b "$COOKIE_JAR" "$API_BASE/csrf"

curl -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  -H 'Content-Type: application/json' \
  -H "Origin: ${API_BASE%/api}" \
  -H 'X-CSRFToken: <csrf-token>' \
  -X POST "$API_BASE/auth/login" \
  --data '{"username":"example-user","password":"<password>"}'

curl -c "$COOKIE_JAR" -b "$COOKIE_JAR" \
  -H 'X-DNS-Mode: real' \
  "$API_BASE/accounts"
```

最后一步假定登录响应中的 `demo_mode` 为 `false`。如果为 `true`，请使用 `X-DNS-Mode: demo` 读取演示账号。后续写请求前请重新获取登录后轮换的 CSRF 令牌。用完后请删除 `$COOKIE_JAR` 指向的临时会话文件。
