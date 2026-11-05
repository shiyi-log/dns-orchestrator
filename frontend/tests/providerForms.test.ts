import test from 'node:test'
import assert from 'node:assert/strict'
import { accountCredentials, editableRecord, ttlLabel, validateRecord } from '../src/providerForms.ts'

test('account credential submission includes only selected provider fields and trims values', () => {
  assert.deepEqual(accountCredentials({ id: 'tencent', name: '腾讯云 DNS', implemented: true, credential_fields: ['secret_id', 'secret_key'] }, {
    token: 'stale-token', secret_id: ' id ', secret_key: ' key ',
  }), { secret_id: 'id', secret_key: 'key' })
})

test('Cloudflare account ID can be omitted while API token remains required', () => {
  const provider = { id: 'cloudflare' as const, name: 'Cloudflare', implemented: true, credential_fields: ['token', 'account_id'], optional_credential_fields: ['account_id'] }
  assert.deepEqual(accountCredentials(provider, { token: 'token', account_id: '' }), { token: 'token' })
  assert.throws(() => accountCredentials(provider, { account_id: 'account' }), /API Token/)
})

test('record editing retains provider metadata and independent copies', () => {
  const record = { id: 'r', type: 'A' as const, name: '@', data: '192.0.2.1', ttl: 1, status: 'active' as const, provider_fields: { proxied: true, comment: 'keep', tags: ['production'] } }
  const draft = editableRecord(record, 'cloudflare')
  assert.deepEqual(draft.provider_fields, record.provider_fields)
  assert.notEqual(draft.provider_fields, record.provider_fields)
  assert.equal(draft.ttl, 1)
  assert.equal(editableRecord(null, 'cloudflare').ttl, 1)
  assert.equal(editableRecord(null, 'aliyun').ttl, 600)
})

test('automatic TTL applies to Cloudflare without relabeling Tencent one-second TTL', () => {
  assert.equal(ttlLabel(1, 'cloudflare'), '自动')
  assert.equal(ttlLabel(1, 'tencent'), '1 秒')
  assert.equal(ttlLabel(600, 'godaddy'), '600 秒')
})

test('record TTL validation follows provider limits', () => {
  const draft = { type: 'A' as const, name: '@', data: '192.0.2.1', ttl: 1 }
  assert.equal(validateRecord(draft, 'cloudflare'), '')
  assert.equal(validateRecord(draft, 'tencent'), '')
  assert.equal(validateRecord({ ...draft, ttl: 30 }, 'tencent'), '')
  assert.equal(validateRecord({ ...draft, ttl: 604800 }, 'tencent'), '')
  assert.match(validateRecord(draft, 'aliyun'), /TTL/)
  assert.match(validateRecord({ ...draft, ttl: 30 }, 'cloudflare'), /TTL/)
  assert.match(validateRecord({ ...draft, ttl: 86401 }, 'cloudflare'), /TTL/)
  assert.match(validateRecord({ ...draft, ttl: 604801 }, 'tencent'), /TTL/)
  assert.match(validateRecord({ ...draft, ttl: 0 }, 'tencent'), /TTL/)
})

test('proxied Cloudflare records require automatic TTL and MX priority is validated', () => {
  assert.match(validateRecord({ type: 'A', name: '@', data: '192.0.2.1', ttl: 600, provider_fields: { proxied: true } }, 'cloudflare'), /自动/)
  assert.match(validateRecord({ type: 'MX', name: '@', data: 'mail.example.com', ttl: 600, priority: -1 }, 'tencent'), /优先级/)
})

test('Aliyun MX priority follows its platform range of 1 through 50', () => {
  const draft = { type: 'MX' as const, name: '@', data: 'mail.example.com', ttl: 600, priority: 1 }
  assert.equal(validateRecord(draft, 'aliyun'), '')
  assert.equal(validateRecord({ ...draft, priority: 50 }, 'aliyun'), '')
  assert.match(validateRecord({ ...draft, priority: 0 }, 'aliyun'), /优先级/)
  assert.match(validateRecord({ ...draft, priority: 51 }, 'aliyun'), /优先级/)
  assert.equal(validateRecord({ ...draft, priority: 0 }, 'tencent'), '')
  assert.equal(validateRecord({ ...draft, priority: 65535 }, 'cloudflare'), '')
})
