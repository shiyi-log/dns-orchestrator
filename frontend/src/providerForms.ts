import type { DNSRecord, ProviderId, ProviderMetadata, RecordDraft } from './types'

export const credentialLabels: Record<string, string> = {
  token: '访问令牌', account_id: 'Account ID', access_key_id: 'AccessKey ID',
  access_key_secret: 'AccessKey Secret', secret_id: 'SecretId', secret_key: 'SecretKey',
}

export function credentialLabel(field: string, provider: ProviderId): string {
  if (field === 'token') return provider === 'cloudflare' ? 'API Token' : '访问令牌（PAT）'
  return credentialLabels[field] ?? field
}

export function accountCredentials(provider: ProviderMetadata, values: Record<string, string>): Record<string, string> {
  const result: Record<string, string> = {}
  for (const field of provider.credential_fields) {
    const value = values[field]?.trim() ?? ''
    if (!value && !provider.optional_credential_fields?.includes(field)) {
      throw new Error(`请填写 ${credentialLabel(field, provider.id)}。`)
    }
    if (value) result[field] = value
  }
  return result
}

export function editableRecord(record: DNSRecord | null, provider: ProviderId): RecordDraft {
  if (!record) return { type: 'A', name: '@', data: '', ttl: provider === 'cloudflare' ? 1 : 600, priority: null, provider_fields: {} }
  const { id: _id, status: _status, ...draft } = record
  return { ...draft, priority: record.priority ?? (record.type === 'MX' ? 10 : null), provider_fields: { ...record.provider_fields } }
}

export function ttlLabel(ttl: number, provider?: ProviderId): string {
  return ttl === 1 && provider === 'cloudflare' ? '自动' : `${ttl} 秒`
}

export function validateRecord(draft: RecordDraft, provider: ProviderId): string {
  if (!draft.name.trim() || !draft.data.trim()) return '主机记录和记录值不能为空。'
  const maxTTL = provider === 'cloudflare' ? 86400 : provider === 'tencent' ? 604800 : undefined
  const minTTL = provider === 'tencent' ? 1 : 60
  if (!Number.isInteger(draft.ttl) || (!(provider === 'cloudflare' && draft.ttl === 1) && draft.ttl < minTTL) || (maxTTL !== undefined && draft.ttl > maxTTL)) {
    return provider === 'cloudflare' ? 'TTL 请选择自动，或填写 60–86400 秒。' : provider === 'tencent' ? 'TTL 请输入 1–604800 秒。' : 'TTL 至少为 60 秒。'
  }
  if (provider === 'cloudflare' && ['A', 'AAAA', 'CNAME'].includes(draft.type) && draft.provider_fields?.proxied === true && draft.ttl !== 1) {
    return 'Cloudflare 代理记录使用自动 TTL。'
  }
  const priorityMin = provider === 'aliyun' ? 1 : 0
  const priorityMax = provider === 'aliyun' ? 50 : 65535
  if (draft.type === 'MX' && (draft.priority == null || !Number.isInteger(draft.priority) || draft.priority < priorityMin || draft.priority > priorityMax)) return `MX 优先级请输入 ${priorityMin}–${priorityMax}。`
  return ''
}
