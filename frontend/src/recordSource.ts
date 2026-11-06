import type { DomainSummary, ProviderAccountSummary, Zone } from './types'

export type RecordSource =
  | { kind: 'account'; accountId: string; zone: string }
  | { kind: 'domain'; domain: string }
  | { kind: 'none' }

export interface AccountDomainSummary extends DomainSummary {
  account_id: string
  account_name: string
  provider_id: ProviderAccountSummary['provider']
}

export interface AccountDomainSyncResult {
  domains: AccountDomainSummary[]
  failures: Array<{ account_id: string; account_name: string; message: string }>
}

export async function withDomainSyncState<T>(
  operation: () => Promise<T>,
  setSyncing: (syncing: boolean) => void,
): Promise<T> {
  setSyncing(true)
  try {
    return await operation()
  } finally {
    setSyncing(false)
  }
}

export function resolveSelectedAccount(
  accounts: ProviderAccountSummary[],
  selectedAccountId: string,
  domainAccountId?: string,
): ProviderAccountSummary | undefined {
  return accounts.find((account) => account.id === domainAccountId)
    ?? accounts.find((account) => account.id === selectedAccountId)
}

export function accountDomainKey(domain: DomainSummary): string {
  return domain.account_id ? JSON.stringify([domain.account_id, domain.domain]) : domain.domain
}

export async function syncAccountDomains(
  accounts: ProviderAccountSummary[],
  listZones: (accountId: string) => Promise<Zone[]>,
): Promise<AccountDomainSyncResult> {
  const results = await Promise.all(accounts.map(async (account) => {
    try {
      return { account, zones: await listZones(account.id), message: '' }
    } catch (error) {
      return {
        account,
        zones: [],
        message: error instanceof Error ? error.message : '域名同步失败',
      }
    }
  }))

  return {
    domains: results.flatMap(({ account, zones }) => zones.map((zone) => ({
      domain: zone.name,
      status: zone.status.toLowerCase(),
      record_count: zone.record_count,
      account_id: account.id,
      account_name: account.display_name,
      provider_id: account.provider,
    }))),
    failures: results
      .filter(({ message }) => message)
      .map(({ account, message }) => ({
        account_id: account.id,
        account_name: account.display_name,
        message,
      })),
  }
}

export function resolveRecordSource(accountId: string, zone: string, domain: string): RecordSource {
  if (accountId) return zone ? { kind: 'account', accountId, zone } : { kind: 'none' }
  return domain ? { kind: 'domain', domain } : { kind: 'none' }
}
