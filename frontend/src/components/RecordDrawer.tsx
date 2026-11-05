import { useEffect, useState } from 'react'
import type { DNSRecord, ProviderId, RecordDraft, RecordType } from '../types'
import { editableRecord, ttlLabel, validateRecord } from '../providerForms'
import Icon from './Icon'
import { useDialog } from '../useDialog'

interface RecordDrawerProps {
  open: boolean
  record: DNSRecord | null
  provider: ProviderId
  onClose: () => void
  onSubmit: (draft: RecordDraft) => Promise<void>
}

const recordTypes: RecordType[] = ['A', 'AAAA', 'CNAME', 'MX', 'TXT', 'NS', 'SRV', 'CAA']

const emptyDraft: RecordDraft = { type: 'A', name: '@', data: '', ttl: 600, priority: null }

export default function RecordDrawer({ open, record, provider, onClose, onSubmit }: RecordDrawerProps) {
  const dialogRef = useDialog(open, onClose)
  const [draft, setDraft] = useState<RecordDraft>(emptyDraft)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setDraft(editableRecord(record, provider))
    setError('')
  }, [record, open, provider])

  if (!open) return null

  const update = <K extends keyof RecordDraft>(key: K, value: RecordDraft[K]) => {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  const updateProviderField = (key: string, value: unknown) => {
    setDraft((current) => ({ ...current, provider_fields: { ...current.provider_fields, [key]: value } }))
  }
  const isCloudflare = provider === 'cloudflare'
  const canProxy = isCloudflare && ['A', 'AAAA', 'CNAME'].includes(draft.type)
  const proxied = canProxy && draft.provider_fields?.proxied === true
  const ttlHint = isCloudflare ? '自动由 Cloudflare 管理；自定义范围为 60–86400 秒。' : provider === 'tencent' ? '范围为 1–604800 秒，最低值取决于域名套餐。' : '至少 60 秒，最低值取决于提供商和域名套餐。'

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    const validationError = validateRecord(draft, provider)
    if (validationError) {
      setError(validationError)
      return
    }
    setSaving(true)
    setError('')
    try {
      await onSubmit(draft)
      onClose()
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="drawer-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section ref={dialogRef} className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
        <div className="drawer-head">
          <div className="drawer-head-main">
            <span className="drawer-heading-icon"><Icon name={record ? 'edit' : 'plus'} size={22} /></span>
            <div>
              <h3 id="drawer-title">{record ? '编辑解析记录' : '新增解析记录'}</h3>
              <p className="drawer-intro">{record ? '更新记录内容，保存前检查下方预览。' : '为当前域名添加一条 DNS 记录。'}</p>
            </div>
          </div>
          <button className="close-button" type="button" onClick={onClose} aria-label="关闭"><Icon name="close" size={20} /></button>
        </div>
        <form onSubmit={submit}>
          <div className="form-grid two">
            <div className="form-field">
              <label htmlFor="record-type">记录类型</label>
              <select id="record-type" value={draft.type} onChange={(event) => { const type = event.target.value as RecordType; setDraft((current) => ({ ...current, type, priority: type === 'MX' ? current.priority ?? 10 : null })) }}>
                {recordTypes.map((type) => <option key={type}>{type}</option>)}
              </select>
            </div>
            <div className="form-field">
              <label htmlFor={isCloudflare ? 'record-ttl-mode' : 'record-ttl'}>TTL（秒）</label>
              {isCloudflare && <select id="record-ttl-mode" aria-label="TTL 模式" value={draft.ttl === 1 ? 'automatic' : 'custom'} disabled={proxied} onChange={(event) => update('ttl', event.target.value === 'automatic' ? 1 : 600)}><option value="automatic">自动</option><option value="custom">自定义</option></select>}
              {(!isCloudflare || draft.ttl !== 1) && <input id="record-ttl" aria-label="TTL 自定义秒数" type="number" min={provider === 'tencent' ? 1 : 60} max={isCloudflare ? 86400 : provider === 'tencent' ? 604800 : undefined} value={draft.ttl} onChange={(event) => update('ttl', Number(event.target.value))} aria-describedby="record-ttl-hint" required />}
              <p className="field-hint" id="record-ttl-hint">{proxied ? 'Cloudflare 代理记录使用自动 TTL。' : ttlHint}</p>
            </div>
          </div>
          <div className="form-field">
            <label htmlFor="record-name">主机记录</label>
            <input id="record-name" value={draft.name} onChange={(event) => update('name', event.target.value)} placeholder="例如：@ 或 www" aria-describedby="record-name-hint" />
            <p className="field-hint" id="record-name-hint">使用 @ 表示根域名，www 表示对应子域名。</p>
          </div>
          <div className="form-field">
            <label htmlFor="record-data">记录值</label>
            <textarea id="record-data" rows={3} value={draft.data} onChange={(event) => update('data', event.target.value)} placeholder="填写 IP 地址、目标域名或文本内容" />
            {draft.type === 'SRV' && <p className="field-hint">格式：优先级 权重 端口 目标，例如 10 5 443 target.example.com.</p>}
            {draft.type === 'CAA' && <p className="field-hint">格式：标记 标签 值，例如 0 issue "letsencrypt.org"</p>}
          </div>
          {draft.type === 'MX' && (
            <div className="form-field">
              <label htmlFor="record-priority">优先级</label>
              <input id="record-priority" type="number" min={provider === 'aliyun' ? 1 : 0} max={provider === 'aliyun' ? 50 : 65535} value={draft.priority ?? 10} onChange={(event) => update('priority', Number(event.target.value))} aria-describedby="record-priority-hint" />
              <p className="field-hint" id="record-priority-hint">{provider === 'aliyun' ? '范围为 1–50，' : '范围为 0–65535，'}数值越小，邮件服务器的优先级越高。</p>
            </div>
          )}
          {isCloudflare && <>
            {canProxy && <div className="form-field"><label htmlFor="record-proxied">代理状态</label><select id="record-proxied" value={proxied ? 'proxied' : 'dns'} onChange={(event) => { const enabled = event.target.value === 'proxied'; setDraft((current) => ({ ...current, ttl: enabled ? 1 : current.ttl, provider_fields: { ...current.provider_fields, proxied: enabled } })) }}><option value="dns">仅 DNS</option><option value="proxied">通过 Cloudflare 代理</option></select><p className="field-hint">代理仅适用于 A、AAAA 和 CNAME 记录。</p></div>}
            <div className="form-field"><label htmlFor="record-comment">备注</label><input id="record-comment" value={String(draft.provider_fields?.comment ?? '')} onChange={(event) => updateProviderField('comment', event.target.value)} placeholder="可选，说明记录用途" /></div>
          </>}
          {provider === 'aliyun' && <div className="form-field"><label htmlFor="record-line">解析线路</label><input id="record-line" value={String(draft.provider_fields?.line ?? 'default')} onChange={(event) => updateProviderField('line', event.target.value)} placeholder="default" /><p className="field-hint">填写该域名支持的线路代码，默认线路为 default。</p></div>}
          {provider === 'tencent' && <>
            <div className="form-field"><label htmlFor="record-line">解析线路</label><input id="record-line" value={String(draft.provider_fields?.record_line ?? '默认')} onChange={(event) => setDraft((current) => { const fields: Record<string, unknown> = { ...current.provider_fields, record_line: event.target.value }; delete fields.line_id; return { ...current, provider_fields: fields } })} placeholder="默认" /><p className="field-hint">填写域名套餐支持的线路名称，默认线路为“默认”。</p></div>
            <div className="form-field"><label htmlFor="record-status">记录状态</label><select id="record-status" value={String(draft.provider_fields?.status ?? 'ENABLE')} onChange={(event) => updateProviderField('status', event.target.value)}><option value="ENABLE">启用</option><option value="DISABLE">停用</option></select></div>
            <div className="form-field"><label htmlFor="record-remark">备注</label><input id="record-remark" value={String(draft.provider_fields?.remark ?? '')} onChange={(event) => updateProviderField('remark', event.target.value)} placeholder="可选，说明记录用途" /></div>
          </>}
          {error && <div className="form-error" role="alert">{error}</div>}
          <div className="drawer-summary">
            <div className="preview-head"><Icon name="records" size={16} /><span>记录预览</span></div>
            <div className="record-preview">
              <span className={`record-type type-${draft.type.toLowerCase()}`}>{draft.type}</span>
              <strong className="preview-host">{draft.name || '尚未填写'}</strong>
              <Icon name="arrow-right" size={16} />
              <span className="preview-value">{draft.data || '等待填写记录值'}</span>
            </div>
            <div className="preview-meta">缓存时间 {ttlLabel(draft.ttl, provider)}{draft.type === 'MX' ? `，优先级 ${draft.priority ?? 10}` : ''}</div>
          </div>
          <div className="drawer-actions">
            <button className="secondary-button" type="button" onClick={onClose}>取消</button>
            <button className="primary-button" type="submit" disabled={saving}><Icon name="check" size={17} />{saving ? '保存中…' : record ? '保存修改' : '保存记录'}</button>
          </div>
        </form>
      </section>
    </div>
  )
}
