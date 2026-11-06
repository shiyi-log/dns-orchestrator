import type { DomainSummary, ProviderAccountSummary } from '../types'
import { accountDomainKey, resolveSelectedAccount } from '../recordSource'
import AccountSwitcher from './AccountSwitcher'
import Icon, { type IconName } from './Icon'

export type ViewKey = 'overview' | 'domains' | 'records' | 'activity' | 'accounts'

interface SidebarProps {
  domains: DomainSummary[]
  selectedDomainKey: string
  onSelectDomain: (domain: string) => void
  accounts: ProviderAccountSummary[]
  selectedAccountId: string
  onSelectAccount: (id: string) => void
  domainCount: number
  activeView: ViewKey
  onSelectView: (view: ViewKey) => void
}

const navigation: { key: ViewKey; icon: IconName; label: string }[] = [
  { key: 'overview', icon: 'overview', label: '概览' },
  { key: 'domains', icon: 'globe', label: '域名' },
  { key: 'records', icon: 'records', label: '解析记录' },
  { key: 'activity', icon: 'activity', label: '变更记录' },
  { key: 'accounts', icon: 'accounts', label: '账号管理' },
]

const domainStatusLabels: Record<string, string> = { active: '解析正常', pending: '同步中', error: '解析异常' }

export default function Sidebar({ domains, selectedDomainKey, onSelectDomain, accounts, selectedAccountId, onSelectAccount, domainCount, activeView, onSelectView }: SidebarProps) {
  const currentDomain = domains.find((domain) => accountDomainKey(domain) === selectedDomainKey)
  const currentAccount = resolveSelectedAccount(accounts, selectedAccountId, currentDomain?.account_id)
  const domainStatus = currentDomain?.status
  const domainStatusLabel = domainStatus ? (domainStatusLabels[domainStatus.toLowerCase()] ?? domainStatus) : domains.length ? '状态未知' : '等待连接'
  const accountStatusLabel = currentAccount?.status === 'active' ? '已连接' : currentAccount?.status === 'error' ? '连接异常' : currentAccount?.status === 'disabled' ? '已停用' : currentAccount ? '待验证' : '本地演示'

  return (
    <aside className="sidebar" aria-label="主导航">
      <div className="brand"><span className="brand-mark"><Icon name="logo" size={26} /></span><span className="brand-copy"><strong className="brand-name">解析中枢</strong><small>DNS Orchestrator</small></span></div>
      <AccountSwitcher accounts={accounts} selectedAccountId={selectedAccountId} domainCount={domainCount} onSelect={onSelectAccount} onManage={() => onSelectView('accounts')} />
      <div className="nav-label">工作区</div>
      <nav className="primary-nav" aria-label="工作区导航">
        {navigation.map(({ key, icon, label }) => (
          <button key={key} className={`nav-item${activeView === key ? ' active' : ''}`} type="button" onClick={() => onSelectView(key)} aria-current={activeView === key ? 'page' : undefined}>
            <Icon className="nav-icon" name={icon} size={19} /><span>{label}</span>
            {key === 'domains' && <span className="nav-meta">{domains.length}</span>}
          </button>
        ))}
      </nav>

      <div className="nav-context">
        <div className="nav-context-label"><Icon name="globe" size={15} />当前域名</div>
        <div className="nav-domain-field">
          <select className="nav-domain-select" value={selectedDomainKey} onChange={(event) => onSelectDomain(event.target.value)} aria-label="选择当前域名" disabled={!domains.length}>
            {!domains.length && <option value="">暂无域名</option>}
            {domains.map((domain) => <option key={accountDomainKey(domain)} value={accountDomainKey(domain)}>{domain.domain}{domain.account_name ? ` · ${domain.account_name}` : ''}</option>)}
          </select>
          <Icon className="select-chevron" name="chevron-down" size={14} />
        </div>
        <div className="nav-context-meta"><div className={`nav-context-status status-${domainStatus?.toLowerCase() ?? 'unknown'}`}><span />{domainStatusLabel}</div><div className="nav-context-count">{currentDomain?.record_count ?? 0} 条记录</div></div>
      </div>

      <div className={`sidebar-foot ${currentAccount?.status === 'error' ? 'sidebar-foot-error' : currentAccount?.status === 'active' ? 'sidebar-foot-active' : 'sidebar-foot-pending'}`}>
        <span className="sidebar-foot-icon"><Icon name="shield" size={17} /></span>
        <div className="sidebar-foot-copy"><span>{currentAccount?.display_name ?? '本地工作区'}</span><span className="sidebar-foot-sub"><span className="connection-indicator" />{accountStatusLabel}</span></div>
      </div>
    </aside>
  )
}
