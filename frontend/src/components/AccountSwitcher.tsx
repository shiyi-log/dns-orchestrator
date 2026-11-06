import type { ProviderAccountSummary } from '../types'
import Icon from './Icon'

interface Props {
  accounts: ProviderAccountSummary[]
  selectedAccountId: string
  domainCount: number
  onSelect: (id: string) => void
  onManage: () => void
}

export default function AccountSwitcher({ accounts, selectedAccountId, domainCount, onSelect, onManage }: Props) {
  const current = accounts.find((account) => account.id === selectedAccountId)
  const statusLabel = current?.status === 'active' ? '已连接' : current?.status === 'error' ? '连接异常' : current?.status === 'disabled' ? '已停用' : '待验证'
  return (
    <div className="account-switcher">
      <div className="account-switcher-label">账号范围</div>
      <div className="account-select-field">
        <Icon className="account-select-icon" name="server" size={17} />
        <select value={selectedAccountId} onChange={(event) => onSelect(event.target.value)} aria-label="选择 DNS 提供商账号" disabled={!accounts.length}>
          {!accounts.length && <option value="">尚未连接账号</option>}
          {accounts.length > 0 && <option value="">全部账号</option>}
          {accounts.map((account) => <option key={account.id} value={account.id}>{account.display_name}</option>)}
        </select>
        <Icon className="select-chevron" name="chevron-down" size={14} />
      </div>
      {current && <div className="account-switcher-meta"><div className={`account-switcher-status status-${current.status}`}><span />{statusLabel}</div><span className="account-domain-count">{domainCount} 个域名</span></div>}
      {!current && accounts.length > 0 && <div className="account-switcher-meta"><div className="account-switcher-status"><span />全部账号</div><span className="account-domain-count">{domainCount} 个域名</span></div>}
      <button className="account-manage-link" type="button" onClick={onManage}>管理账号<Icon name="chevron-right" size={13} /></button>
    </div>
  )
}
