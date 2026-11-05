export type RecordSource =
  | { kind: 'account'; accountId: string; zone: string }
  | { kind: 'domain'; domain: string }
  | { kind: 'none' }

export function resolveRecordSource(accountId: string, zone: string, domain: string): RecordSource {
  if (accountId) return zone ? { kind: 'account', accountId, zone } : { kind: 'none' }
  return domain ? { kind: 'domain', domain } : { kind: 'none' }
}
