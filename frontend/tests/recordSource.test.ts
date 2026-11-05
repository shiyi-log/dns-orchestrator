import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveRecordSource } from '../src/recordSource.ts'

test('uses account zone records when an account and zone are selected', () => {
  assert.deepEqual(resolveRecordSource('account-1', 'example.com', 'example.com'), {
    kind: 'account',
    accountId: 'account-1',
    zone: 'example.com',
  })
})

test('does not fall back to demo records while an account is still loading zones', () => {
  assert.deepEqual(resolveRecordSource('account-1', '', 'example.com'), { kind: 'none' })
})

test('uses domain records only when no provider account is selected', () => {
  assert.deepEqual(resolveRecordSource('', '', 'example.com'), { kind: 'domain', domain: 'example.com' })
  assert.deepEqual(resolveRecordSource('', '', ''), { kind: 'none' })
})
