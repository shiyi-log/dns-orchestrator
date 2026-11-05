import type { ProviderAccountSummary, ProviderMetadata } from '../types'
import Icon from './Icon'

interface Props {
  accounts: ProviderAccountSummary[]
  providers: ProviderMetadata[]
  onVerify: (account: ProviderAccountSummary) => void
  onSetDefault: (account: ProviderAccountSummary) => void
  onDelete: (account: ProviderAccountSummary) => void
}

export default function AccountTable({ accounts, providers, onVerify, onSetDefault, onDelete }: Props) {
  const providerName = (id: string) => providers.find((provider) => provider.id === id)?.name ?? id
  return (
    <div className="account-table-shell">
      <table className="account-table">
        <thead><tr><th>账号名称</th><th>DNS 提供商</th><th>连接状态</th><th>域名数量</th><th>默认账号</th><th>最近验证</th><th className="actions-heading">操作</th></tr></thead>
        <tbody>
          {accounts.map((account) => (
            <tr key={account.id}>
              <td className="host" data-label="账号名称"><span className="account-name">{account.display_name}</span></td>
              <td data-label="DNS 提供商"><span className="provider-cell"><span className={`provider-mark provider-${account.provider}`}><Icon name="globe" size={16} /></span><span>{providerName(account.provider)}</span></span></td>
              <td data-label="连接状态"><span className={`status status-${account.status}`} title={account.last_error ?? undefined}><span className="status-dot" />{account.status === 'active' ? '已连接' : account.status === 'error' ? '连接异常' : account.status === 'disabled' ? '已停用' : '待验证'}</span></td>
              <td data-label="域名数量"><span className="account-zone-count">{account.zone_count}</span><span className="table-unit"> 个域名</span></td>
              <td data-label="默认账号">{account.is_default ? <span className="default-mark"><Icon name="check" size={12} />默认</span> : <button className="text-button" type="button" onClick={() => onSetDefault(account)}>设为默认</button>}</td>
              <td className="account-verified-at" data-label="最近验证">{account.last_verified_at ? <time dateTime={account.last_verified_at}>{new Date(account.last_verified_at).toLocaleString('zh-CN')}</time> : '未验证'}</td>
              <td data-label="操作"><div className="actions account-actions"><button className="text-button" type="button" onClick={() => onVerify(account)} aria-label={`验证账号 ${account.display_name}`}><Icon name="refresh" size={14} />验证</button><button className="text-button danger-text" type="button" onClick={() => onDelete(account)} aria-label={`删除账号 ${account.display_name}`}><Icon name="trash" size={14} />删除</button></div></td>
            </tr>
          ))}
          {accounts.length === 0 && <tr><td className="empty-cell" colSpan={7}><div className="account-empty"><Icon name="accounts" size={28} /><strong>尚未连接 DNS 账号</strong><span>点击“添加账号”，连接你的 DNS 提供商。</span></div></td></tr>}
        </tbody>
      </table>
    </div>
  )
}
