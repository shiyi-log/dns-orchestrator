import { useEffect, useState } from 'react'
import type { AccountCreate, AccountUpdate, ProviderAccountSummary, ProviderMetadata } from '../types'
import { accountCredentials, credentialLabel } from '../providerForms'
import Icon from './Icon'
import { useDialog } from '../useDialog'

interface Props {
  open: boolean
  providers: ProviderMetadata[]
  account: ProviderAccountSummary | null
  cloudflareOAuthConfigured: boolean
  onClose: () => void
  onOAuthConnect: () => void
  onSubmit: (payload: AccountCreate | AccountUpdate) => Promise<void>
}

export default function AccountDrawer({ open, providers, account, cloudflareOAuthConfigured, onClose, onOAuthConnect, onSubmit }: Props) {
  const dialogRef = useDialog(open, onClose)
  const [provider, setProvider] = useState<'godaddy' | 'cloudflare' | 'aliyun' | 'tencent'>('godaddy')
  const [displayName, setDisplayName] = useState('')
  const [credentials, setCredentials] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (!open) return
    setProvider(account?.provider ?? 'godaddy')
    setDisplayName(account?.display_name ?? '')
    setCredentials({})
    setError('')
  }, [open, account])
  if (!open) return null
  const selectedProvider = providers.find((item) => item.id === provider)
  const supported = selectedProvider?.implemented === true
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!displayName.trim()) { setError('请填写账号名称。'); return }
    if (!selectedProvider || !supported) { setError('请选择已支持的提供商。'); return }
    let credential: Record<string, string> | undefined
    const hasCredentialInput = Object.values(credentials).some((value) => value.trim())
    if (!account || hasCredentialInput) {
      try { credential = accountCredentials(selectedProvider, credentials) }
      catch (validationError) { setError(validationError instanceof Error ? validationError.message : '请填写完整凭证。'); return }
    }
    setSaving(true); setError('')
    const payload = account
      ? { display_name: displayName.trim(), ...(credential ? { credential } : {}) }
      : { provider, display_name: displayName.trim(), credential: credential ?? {} }
    try { await onSubmit(payload); onClose() }
    catch (submitError) { setError(submitError instanceof Error ? submitError.message : '保存账号失败') }
    finally { setSaving(false) }
  }
  return (
    <div className="drawer-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
    <section ref={dialogRef} className="drawer" role="dialog" aria-modal="true" aria-labelledby="account-drawer-title">
        <div className="drawer-head">
          <div className="drawer-head-main">
            <span className="drawer-heading-icon"><Icon name="accounts" size={22} /></span>
            <div>
              <h3 id="account-drawer-title">{account ? '编辑云服务账号' : '添加云服务账号'}</h3>
              <p className="drawer-intro">{account ? '更新账号名称或替换连接凭证。' : '连接提供商，集中管理账号下的域名。'}</p>
            </div>
          </div>
          <button className="close-button" type="button" onClick={onClose} aria-label="关闭"><Icon name="close" size={20} /></button>
        </div>
        <form onSubmit={submit}>
          <div className="form-field">
            <label htmlFor="account-provider">提供商</label>
            <select id="account-provider" value={provider} disabled={Boolean(account)} onChange={(event) => { setProvider(event.target.value as typeof provider); setCredentials({}); setError('') }}>
              {providers.map((item) => <option key={item.id} value={item.id}>{item.name}{item.implemented ? '' : '（即将支持）'}</option>)}
            </select>
          </div>
          {!account && provider === 'cloudflare' && cloudflareOAuthConfigured && <div className="form-field"><button className="secondary-button" type="button" onClick={onOAuthConnect}><Icon name="globe" size={16} />登录 Cloudflare 并授权</button></div>}
          <div className="form-field">
            <label htmlFor="account-name">账号名称</label>
            <input id="account-name" value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="例如：生产环境 GoDaddy" aria-describedby="account-name-hint" />
            <p className="field-hint" id="account-name-hint">使用便于辨认的名称，方便在多个账号间切换。</p>
          </div>
          {selectedProvider?.credential_fields.map((field) => {
            const optional = selectedProvider.optional_credential_fields?.includes(field)
            const secret = /token|secret|key$/i.test(field)
            return <div className="form-field" key={`${provider}:${field}`}>
              <label htmlFor={`account-${field}`}>{credentialLabel(field, provider)}{optional ? '（可选）' : ''}</label>
              <input id={`account-${field}`} type={secret ? 'password' : 'text'} autoComplete={secret ? 'new-password' : 'off'} value={credentials[field] ?? ''} onChange={(event) => setCredentials((values) => ({ ...values, [field]: event.target.value }))} placeholder={account ? `留空以保留现有${credentialLabel(field, provider)}` : provider === 'cloudflare' && cloudflareOAuthConfigured ? '或通过上方按钮登录授权' : `填写 ${credentialLabel(field, provider)}`} aria-describedby={`account-${field}-hint`} required={!account && !(provider === 'cloudflare' && cloudflareOAuthConfigured) && !optional} spellCheck={false} />
              <p className="field-hint" id={`account-${field}-hint`}>{account ? '替换凭证时请填写该提供商所需的全部必填字段；全部留空则保留现有凭证。' : field === 'account_id' ? '填写后仅显示该 Cloudflare 账号下的域名，留空显示所有可访问域名。' : field === 'token' ? '令牌需具备域名读取与 DNS 记录管理权限。' : '使用具有域名读取与 DNS 记录管理权限的 API 密钥。'}</p>
            </div>
          })}
          {!supported && <div className="form-error" role="status">该提供商即将支持，请先选择已开放的提供商。</div>}
          {error && <div className="form-error" role="alert">{error}</div>}
          <div className="drawer-summary credential-note">
            <div className="preview-head"><Icon name="shield" size={17} /><span>凭证加密保存</span></div>
            <p>{account ? '凭证会在服务器加密存储，留空时保留已保存的凭证。' : '凭证会在服务器加密存储，保存后可单独验证连接。'}</p>
          </div>
          <div className="drawer-actions">
            <button className="secondary-button" type="button" onClick={onClose}>取消</button>
            <button className="primary-button" type="submit" disabled={saving || !supported}><Icon name="check" size={17} />{saving ? '保存中…' : account ? '保存修改' : '保存账号'}</button>
          </div>
        </form>
      </section>
    </div>
  )
}
