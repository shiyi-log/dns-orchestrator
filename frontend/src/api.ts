import type { AccountCreate, AccountUpdate, ActivityEntry, DNSRecord, DomainSummary, ProviderAccountSummary, ProviderMetadata, RecordDraft, Zone } from './types'

const API_BASE = import.meta.env?.VITE_API_BASE_URL ?? '/api'
let csrfRequest: Promise<string> | null = null
let workspaceMode: 'real' | 'demo' = 'real'

export interface AuthUser {
  username: string
  display_name: string
}

export interface AuthSession {
  authenticated: boolean
  user: AuthUser | null
  demo_mode: boolean
  login_required: boolean
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const method = options?.method ?? 'GET'
  const headers: Record<string, string> = { 'Content-Type': 'application/json', ...(options?.headers as Record<string, string> | undefined) }
  // 在获取 CSRF 前固定工作区，防止等待期间切换模式使请求误投到另一侧。
  if (!path.startsWith('/auth/')) headers['X-DNS-Mode'] = workspaceMode
  if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method.toUpperCase())) {
    // 等待期间如已切换会话，旧请求不能借用新会话的令牌继续写入。
    const pending = csrfRequest ??= fetchCsrfToken()
    try {
      headers['X-CSRFToken'] = await pending
    } catch (error) {
      if (csrfRequest === pending) csrfRequest = null
      throw error
    }
    if (csrfRequest !== pending) throw new Error('会话已变更，请重新操作')
  }
  const sentCsrfRequest = csrfRequest
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: 'include',
    headers,
  })
  // 成功切换会话时始终清空令牌。迟到的 403 只能使发出请求时的令牌失效。
  const sessionChanged = response.ok && (path === '/auth/login' || path === '/auth/logout' || path === '/auth/mode')
  if (sessionChanged || (response.status === 403 && csrfRequest === sentCsrfRequest)) {
    csrfRequest = null
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    // 提供商的 401 只代表该平台凭证失效，管理台会话仍可用于修正账号。
    if (response.status === 401 && payload.code === 'login_required') {
      csrfRequest = null
      window.dispatchEvent(new Event('dns-auth-expired'))
    }
    throw new Error(payload.detail ?? `请求失败（HTTP ${response.status}）`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

async function fetchCsrfToken(): Promise<string> {
  const response = await fetch(`${API_BASE}/csrf`, { credentials: 'include' })
  const payload = response.ok ? await response.json().catch(() => null) : null
  if (typeof payload?.csrf_token !== 'string' || !payload.csrf_token.trim()) {
    throw new Error('获取 CSRF 令牌失败，请重试')
  }
  return payload.csrf_token
}

async function sessionRequest(path: string, payload?: object): Promise<AuthSession> {
  const session = await request<AuthSession>(path, payload ? { method: 'POST', body: JSON.stringify(payload) } : undefined)
  workspaceMode = session.demo_mode ? 'demo' : 'real'
  return session
}

export const api = {
  currentUser: () => sessionRequest('/auth/me'),
  login: (username: string, password: string) => sessionRequest('/auth/login', { username, password }),
  setDemoMode: (demoMode: boolean) => sessionRequest('/auth/mode', { demo_mode: demoMode }),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  cloudflareOAuthConfigured: async () => {
    const response = await request<{ cloudflare: { configured: boolean } }>('/oauth/status')
    return response.cloudflare.configured
  },
  startCloudflareOAuth: async () => {
    const response = await request<{ authorization_url: string }>('/oauth/cloudflare/start', { method: 'POST' })
    window.location.assign(response.authorization_url)
  },
  listProviders: () => request<ProviderMetadata[]>('/providers'),
  listAccounts: () => request<ProviderAccountSummary[]>('/accounts'),
  createAccount: (payload: AccountCreate) => request<ProviderAccountSummary>('/accounts', { method: 'POST', body: JSON.stringify(payload) }),
  updateAccount: (id: string, payload: AccountUpdate) => request<ProviderAccountSummary>(`/accounts/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteAccount: (id: string) => request<void>(`/accounts/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  verifyAccount: (id: string) => request<ProviderAccountSummary>(`/accounts/${encodeURIComponent(id)}/verify`, { method: 'POST' }),
  setDefaultAccount: (id: string) => request<ProviderAccountSummary>(`/accounts/${encodeURIComponent(id)}/set-default`, { method: 'POST' }),
  listZones: (accountId: string) => request<Zone[]>(`/accounts/${encodeURIComponent(accountId)}/zones`),
  listAccountRecords: async (accountId: string, zone: string) => {
    const records = await request<Array<DNSRecord & { content?: string }>>(`/accounts/${encodeURIComponent(accountId)}/zones/${encodeURIComponent(zone)}/records`)
    return records.map((record) => ({ ...record, data: record.data ?? record.content ?? '' }))
  },
  createAccountRecord: (accountId: string, zone: string, payload: RecordDraft) => request<DNSRecord>(`/accounts/${encodeURIComponent(accountId)}/zones/${encodeURIComponent(zone)}/records`, { method: 'POST', body: JSON.stringify({ type: payload.type, name: payload.name, content: payload.data, ttl: payload.ttl, priority: payload.priority, provider_fields: payload.provider_fields }) }),
  updateAccountRecord: (accountId: string, zone: string, id: string, payload: RecordDraft) => request<DNSRecord>(`/accounts/${encodeURIComponent(accountId)}/zones/${encodeURIComponent(zone)}/records/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ type: payload.type, name: payload.name, content: payload.data, ttl: payload.ttl, priority: payload.priority, provider_fields: payload.provider_fields }) }),
  deleteAccountRecord: (accountId: string, zone: string, id: string) => request<void>(`/accounts/${encodeURIComponent(accountId)}/zones/${encodeURIComponent(zone)}/records/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  listDomains: () => request<DomainSummary[]>('/domains'),
  listRecords: (domain: string) => request<DNSRecord[]>(`/domains/${encodeURIComponent(domain)}/records`),
  listActivity: () => request<ActivityEntry[]>('/activity'),
  createRecord: (domain: string, payload: RecordDraft) =>
    request<DNSRecord>(`/domains/${encodeURIComponent(domain)}/records`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateRecord: (domain: string, id: string, payload: RecordDraft) =>
    request<DNSRecord>(`/domains/${encodeURIComponent(domain)}/records/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteRecord: (domain: string, id: string) =>
    request<void>(`/domains/${encodeURIComponent(domain)}/records/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
}
