import test from 'node:test'
import assert from 'node:assert/strict'
import { api } from '../src/api.ts'

test('account updates use PATCH and omit credentials when only renaming', async () => {
  const originalFetch = globalThis.fetch
  let request: { url: string, method: string, body: Record<string, unknown> } | undefined
  globalThis.fetch = async (input, options) => {
    if (String(input).endsWith('/csrf')) return new Response(JSON.stringify({ csrf_token: 'csrf-test' }), { status: 200 })
    request = {
      url: String(input),
      method: String(options?.method),
      body: options?.body ? JSON.parse(String(options.body)) : {},
    }
    return new Response(JSON.stringify({ id: 'account-1', display_name: '生产账号' }), { status: 200 })
  }
  try {
    await api.updateAccount('account-1', { display_name: '生产账号' })
    assert.deepEqual(request, {
      url: '/api/accounts/account-1',
      method: 'PATCH',
      body: { display_name: '生产账号' },
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('account record writes retain provider fields for create and update', async () => {
  const originalFetch = globalThis.fetch
  const requests: Array<{ url: string, body: Record<string, unknown> }> = []
  globalThis.fetch = async (input, options) => {
    if (String(input).endsWith('/csrf')) return new Response(JSON.stringify({ csrf_token: 'csrf-test' }), { status: 200 })
    requests.push({ url: String(input), body: JSON.parse(String(options?.body)) })
    return new Response(JSON.stringify({ id: 'r', type: 'A', name: '@', content: '192.0.2.1', ttl: 1, status: 'active' }), { status: 200 })
  }
  try {
    const draft = { type: 'A' as const, name: '@', data: '192.0.2.1', ttl: 1, provider_fields: { proxied: true, comment: 'keep', tags: ['prod'] } }
    await api.createAccountRecord('a', 'example.com', draft)
    await api.updateAccountRecord('a', 'example.com', 'r', draft)
    assert.equal(requests.length, 2)
    for (const request of requests) {
      assert.equal(request.body.content, '192.0.2.1')
      assert.equal(request.body.ttl, 1)
      assert.deepEqual(request.body.provider_fields, draft.provider_fields)
    }
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('authentication requests use the session cookie and CSRF token', async () => {
  const originalFetch = globalThis.fetch
  const requests: Array<{ url: string, method: string, csrf: string | undefined, credentials: RequestCredentials | undefined }> = []
  let csrfCredentials: RequestCredentials | undefined
  globalThis.fetch = async (input, options) => {
    const url = String(input)
    if (url.endsWith('/auth/logout')) return new Response(null, { status: 204 })
    if (url.endsWith('/csrf')) {
      csrfCredentials = options?.credentials
      return new Response(JSON.stringify({ csrf_token: 'csrf-auth' }), { status: 200 })
    }
    requests.push({
      url,
      method: String(options?.method ?? 'GET'),
      csrf: (options?.headers as Record<string, string> | undefined)?.['X-CSRFToken'],
      credentials: options?.credentials,
    })
    return new Response(JSON.stringify({ authenticated: true, user: { username: 'admin', display_name: '管理员' } }), { status: 200 })
  }
  try {
    await api.logout()
    requests.length = 0
    csrfCredentials = undefined
    await api.login('admin', 'password')
    await api.currentUser()
    assert.equal(requests.length, 2)
    assert.deepEqual(requests.map(({ url, method, credentials }) => ({ url, method, credentials })), [
      { url: '/api/auth/login', method: 'POST', credentials: 'include' },
      { url: '/api/auth/me', method: 'GET', credentials: 'include' },
    ])
    assert.equal(csrfCredentials, 'include')
    assert.ok(requests[0].csrf)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('切换成功后刷新 CSRF 并更新写请求模式，退出失败时保留演示模式', async () => {
  const originalFetch = globalThis.fetch
  const writes: string[] = []
  const session = { authenticated: true, user: { username: 'admin', display_name: '管理员' }, login_required: true, demo_mode: false }
  let csrf = 'before-login'
  let rejectExit = true
  globalThis.fetch = async (input, options) => {
    const url = String(input)
    const headers = new Headers(options?.headers)
    if (url === '/api/csrf') return Response.json({ csrf_token: csrf })
    if (url === '/api/auth/login') {
      csrf = 'after-login'
      return Response.json(session)
    }
    if (url === '/api/auth/me') return Response.json(session)
    assert.equal(headers.get('X-CSRFToken'), csrf)
    if (url === '/api/auth/mode') {
      assert.equal(options?.method, 'POST')
      assert.equal(options.credentials, 'include')
      const body = JSON.parse(String(options.body))
      assert.deepEqual(body, { demo_mode: !session.demo_mode })
      if (!body.demo_mode && rejectExit) return Response.json({ detail: '退出失败' }, { status: 409 })
      session.demo_mode = body.demo_mode
      csrf = session.demo_mode ? 'after-enter' : 'after-exit'
      return Response.json(session)
    }
    writes.push(String(headers.get('X-DNS-Mode')))
    return Response.json({})
  }
  try {
    await api.login('admin', 'password')
    await api.verifyAccount('a')
    await api.setDemoMode(true)
    await api.deleteAccountRecord('demo', 'example.com', 'r')
    await assert.rejects(api.setDemoMode(false), /退出失败/)
    await api.deleteRecord('example.com', 'r')
    rejectExit = false
    await api.setDemoMode(false)
    await api.updateAccount('a', { display_name: '新账号' })
    session.demo_mode = true
    await api.currentUser()
    await api.deleteRecord('example.com', 'r')
    assert.deepEqual(writes, ['real', 'demo', 'demo', 'real', 'demo'])
  } finally {
    globalThis.fetch = originalFetch
  }
})
