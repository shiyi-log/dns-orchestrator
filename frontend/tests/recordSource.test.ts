import test from 'node:test'
import assert from 'node:assert/strict'
import * as recordSource from '../src/recordSource.ts'
import type { ProviderAccountSummary, Zone } from '../src/types.ts'

const syncAccountDomains = (recordSource as unknown as {
  syncAccountDomains?: (
    accounts: ProviderAccountSummary[],
    listZones: (accountId: string) => Promise<Zone[]>,
  ) => Promise<{
    domains: Array<{ domain: string; status: string; record_count: number; account_id: string; account_name: string; provider_id: string }>
    failures: Array<{ account_id: string; account_name: string; message: string }>
  }>
}).syncAccountDomains

const withDomainSyncState = (recordSource as unknown as {
  withDomainSyncState?: <T>(operation: () => Promise<T>, setSyncing: (syncing: boolean) => void) => Promise<T>
}).withDomainSyncState

const resolveSelectedAccount = (recordSource as unknown as {
  resolveSelectedAccount?: (
    accounts: ProviderAccountSummary[],
    selectedAccountId: string,
    domainAccountId?: string,
  ) => ProviderAccountSummary | undefined
}).resolveSelectedAccount

const account = (id: string, display_name: string, provider: ProviderAccountSummary['provider']): ProviderAccountSummary => ({
  id,
  display_name,
  provider,
  status: 'active',
  is_default: false,
  zone_count: 1,
})

test('synchronizes every account and keeps same-name domains separated by account', async () => {
  assert.equal(typeof syncAccountDomains, 'function', 'account domain sync should aggregate zones from every account')
  if (!syncAccountDomains) return

  const result = await syncAccountDomains([
    account('cf-1', 'Cloudflare production', 'cloudflare'),
    account('ali-1', 'Aliyun production', 'aliyun'),
  ], async (accountId) => [{
    id: `${accountId}-zone`,
    name: 'example.com',
    status: 'active',
    record_count: accountId === 'cf-1' ? 3 : 5,
  }])

  assert.deepEqual(result, {
    domains: [
      { domain: 'example.com', status: 'active', record_count: 3, account_id: 'cf-1', account_name: 'Cloudflare production', provider_id: 'cloudflare' },
      { domain: 'example.com', status: 'active', record_count: 5, account_id: 'ali-1', account_name: 'Aliyun production', provider_id: 'aliyun' },
    ],
    failures: [],
  })
  assert.notEqual(recordSource.accountDomainKey?.(result.domains[0]), recordSource.accountDomainKey?.(result.domains[1]))
})

test('normalizes provider zone statuses before rendering', async () => {
  assert.equal(typeof syncAccountDomains, 'function', 'account domain sync should normalize provider status casing')
  if (!syncAccountDomains) return

  const result = await syncAccountDomains([
    account('gd-1', 'GoDaddy production', 'godaddy'),
  ], async () => [{ id: 'zone-1', name: 'example.org', status: 'ACTIVE', record_count: 4 }])

  assert.equal(result.domains[0]?.status, 'active')
})

test('keeps successful account domains visible when another account sync fails', async () => {
  assert.equal(typeof syncAccountDomains, 'function', 'account domain sync should report per-account failures')
  if (!syncAccountDomains) return

  const result = await syncAccountDomains([
    account('cf-1', 'Cloudflare production', 'cloudflare'),
    account('ali-1', 'Aliyun production', 'aliyun'),
  ], async (accountId) => {
    if (accountId === 'ali-1') throw new Error('credential rejected')
    return [{ id: 'zone-1', name: 'example.net', status: 'active', record_count: 2 }]
  })

  assert.deepEqual(result, {
    domains: [
      { domain: 'example.net', status: 'active', record_count: 2, account_id: 'cf-1', account_name: 'Cloudflare production', provider_id: 'cloudflare' },
    ],
    failures: [{ account_id: 'ali-1', account_name: 'Aliyun production', message: 'credential rejected' }],
  })
})

test('keeps the domain sync indicator active until the initial sync settles', async () => {
  assert.equal(typeof withDomainSyncState, 'function', 'initial domain sync should expose its pending state')
  if (!withDomainSyncState) return

  let isSyncing = false
  let finish!: (value: string[]) => void
  const pending = new Promise<string[]>((resolve) => { finish = resolve })
  const operation = withDomainSyncState(() => pending, (value) => { isSyncing = value })

  assert.equal(isSyncing, true)
  finish(['example.com'])
  assert.deepEqual(await operation, ['example.com'])
  assert.equal(isSyncing, false)
})

test('retains filtered account context when it has no selected domain', () => {
  assert.equal(typeof resolveSelectedAccount, 'function', 'the account filter should remain the visible account context without a domain')
  if (!resolveSelectedAccount) return

  const accounts = [
    account('cf-1', 'Cloudflare production', 'cloudflare'),
    account('ali-1', 'Aliyun production', 'aliyun'),
  ]

  assert.equal(resolveSelectedAccount(accounts, 'ali-1')?.id, 'ali-1')
  assert.equal(resolveSelectedAccount(accounts, 'ali-1', 'cf-1')?.id, 'cf-1')
})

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
