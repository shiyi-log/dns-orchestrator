import test from 'node:test'
import assert from 'node:assert/strict'
import { api } from '../src/api.ts'

test('account record writes retain provider fields for create and update', async () => {
  const originalFetch = globalThis.fetch
  const requests: Array<{ url: string, body: Record<string, unknown> }> = []
  globalThis.fetch = async (input, options) => {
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
