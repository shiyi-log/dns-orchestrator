import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { api, type AuthSession } from './api'
import { accountDomainKey, resolveRecordSource, resolveSelectedAccount, syncAccountDomains, withDomainSyncState } from './recordSource'
import Sidebar, { type ViewKey } from './components/Sidebar'
import RecordDrawer from './components/RecordDrawer'
import RecordTable from './components/RecordTable'
import AccountDrawer from './components/AccountDrawer'
import AccountTable from './components/AccountTable'
import Icon from './components/Icon'
import { accountConnection, domainConnection } from './presentation'
import type { AccountCreate, AccountUpdate, ActivityEntry, DNSRecord, DomainSummary, ProviderAccountSummary, ProviderMetadata, RecordDraft } from './types'

const viewTitles: Record<ViewKey, string> = {
  overview: '运行概览',
  domains: '域名',
  records: '解析记录',
  activity: '变更记录',
  accounts: '账号管理',
}

const demoExitKey = 'dns-demo-exited'

function rememberDemoExit(exited: boolean) {
  try {
    if (exited) sessionStorage.setItem(demoExitKey, '1')
    else sessionStorage.removeItem(demoExitKey)
  } catch {
    // 浏览器禁用网页存储时，本页仍可退出演示。
  }
}

interface DashboardProps {
  session: AuthSession
  initialPage: ViewKey
  onSessionChange: (session: AuthSession | null) => void
  onDemoExit: () => void
}

function Dashboard({ session, initialPage, onSessionChange, onDemoExit }: DashboardProps) {
  const { user, demo_mode: demoMode, login_required: loginRequired } = session
  const [pendingAction, setPendingAction] = useState<'mode' | 'logout' | null>(null)
  const [sessionError, setSessionError] = useState('')
  const [domains, setDomains] = useState<DomainSummary[]>([])
  const [selectedDomainKey, setSelectedDomainKey] = useState('')
  const [records, setRecords] = useState<DNSRecord[]>([])
  const [activity, setActivity] = useState<ActivityEntry[]>([])
  const [activityLoading, setActivityLoading] = useState(false)
  const [activityError, setActivityError] = useState('')
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState('ALL')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [editingRecord, setEditingRecord] = useState<DNSRecord | null>(null)
  const [accounts, setAccounts] = useState<ProviderAccountSummary[]>([])
  const [providers, setProviders] = useState<ProviderMetadata[]>([])
  const [selectedAccountId, setSelectedAccountId] = useState('')
  const [domainSyncing, setDomainSyncing] = useState(false)
  const [domainSyncFailures, setDomainSyncFailures] = useState<Array<{ account_id: string; account_name: string; message: string }>>([])
  const [accountDrawerOpen, setAccountDrawerOpen] = useState(false)
  const [editingAccount, setEditingAccount] = useState<ProviderAccountSummary | null>(null)
  const [cloudflareOAuthConfigured, setCloudflareOAuthConfigured] = useState(false)
  const [page, setPage] = useState<ViewKey>(initialPage)
  const [recordRevision, setRecordRevision] = useState(0)

  const selectedDomainInfo = domains.find((domain) => accountDomainKey(domain) === selectedDomainKey)
  const selectedDomain = selectedDomainInfo?.domain ?? ''
  const selectedAccount = resolveSelectedAccount(accounts, selectedAccountId, selectedDomainInfo?.account_id)
  const source = resolveRecordSource(
    selectedDomainInfo?.account_id ?? '',
    selectedDomainInfo?.account_id ? selectedDomainInfo.domain : '',
    selectedDomainInfo?.account_id ? '' : selectedDomain,
  )
  const visibleDomains = useMemo(
    () => selectedAccountId ? domains.filter((domain) => domain.account_id === selectedAccountId) : domains,
    [domains, selectedAccountId],
  )

  useEffect(() => {
    let active = true
    void withDomainSyncState(async () => {
      const [accountResult, providerResult] = await Promise.all([api.listAccounts(), api.listProviders()])
        if (!active) return
        setAccounts(accountResult)
        setProviders(providerResult)
        if (!demoMode) setCloudflareOAuthConfigured(await api.cloudflareOAuthConfigured().catch(() => false))
        const authorizedAccountId = new URL(window.location.href).searchParams.get('cloudflare_authorized')
        if (!demoMode && authorizedAccountId) {
          window.history.replaceState({}, '', window.location.pathname)
          setNotice('Cloudflare 已授权并连接')
          window.setTimeout(() => setNotice(''), 2600)
        }
        if (accountResult.length) {
          const result = await syncAccountDomains(accountResult, api.listZones)
          if (!active) return
          setDomains(result.domains)
          setDomainSyncFailures(result.failures)
          setAccounts((items) => items.map((account) => result.failures.some((failure) => failure.account_id === account.id)
            ? account
            : { ...account, zone_count: result.domains.filter((domain) => domain.account_id === account.id).length }))
          const next = result.domains[0]
          setSelectedDomainKey(next ? accountDomainKey(next) : '')
          if (!next) setLoading(false)
        } else {
          const result = await api.listDomains()
          if (active) {
            if (!demoMode && !result.length) setPage((current) => current === 'records' ? 'accounts' : current)
            setDomains(result)
            setSelectedDomainKey(result[0] ? accountDomainKey(result[0]) : '')
            setLoading(false)
          }
        }
    }, setDomainSyncing)
      .catch((loadError) => {
        if (active) {
          setError(loadError instanceof Error ? loadError.message : '读取账号和域名失败')
          setLoading(false)
        }
      })
    return () => { active = false }
  }, [])

  useEffect(() => {
    let active = true
    if (source.kind === 'none') {
      setRecords([])
      return () => { active = false }
    }
    setLoading(true)
    setRecords([])
    setError('')
    const request = source.kind === 'account'
      ? api.listAccountRecords(source.accountId, source.zone)
      : api.listRecords(source.domain)
    request
      .then((result) => { if (active) setRecords(result) })
      .catch((loadError) => {
        if (active) setError(loadError instanceof Error ? loadError.message : '读取解析记录失败')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [source.kind, source.kind === 'account' ? source.accountId : '', source.kind === 'account' ? source.zone : '', source.kind === 'domain' ? source.domain : '', recordRevision])

  useEffect(() => {
    if (page !== 'activity') return
    let active = true
    setActivityLoading(true)
    setActivityError('')
    api.listActivity()
      .then((result) => { if (active) setActivity(result) })
      .catch((loadError) => { if (active) setActivityError(loadError instanceof Error ? loadError.message : '读取变更记录失败') })
      .finally(() => { if (active) setActivityLoading(false) })
    return () => { active = false }
  }, [page])

  const filteredRecords = useMemo(() => records.filter((record) => {
    const matchesSearch = `${record.name} ${record.data}`.toLowerCase().includes(search.toLowerCase())
    return matchesSearch && (typeFilter === 'ALL' || record.type === typeFilter)
  }), [records, search, typeFilter])

  const recordTypeCounts = useMemo(() => records.reduce<Record<string, number>>((counts, record) => {
    counts[record.type] = (counts[record.type] ?? 0) + 1
    return counts
  }, {}), [records])
  const providerNames = useMemo(() => new Map(providers.map((provider) => [provider.id, provider.name])), [providers])
  const accountNames = useMemo(() => new Map(accounts.map((account) => [account.id, account.display_name])), [accounts])
  const accountProviders = useMemo(() => new Map(accounts.map((account) => [account.id, account.provider])), [accounts])

  const selectDomain = (domainKey: string) => {
    setSelectedDomainKey(domainKey)
    setPage('records')
  }

  const selectAccount = (accountId: string) => {
    setSelectedAccountId(accountId)
    setRecords([])
    setError('')
    const matchingDomains = accountId ? domains.filter((domain) => domain.account_id === accountId) : domains
    const selected = matchingDomains.find((domain) => accountDomainKey(domain) === selectedDomainKey) ?? matchingDomains[0]
    setSelectedDomainKey(selected ? accountDomainKey(selected) : '')
    setLoading(Boolean(selected))
  }

  const refreshDomainList = async (sourceAccounts = accounts, accountFilterId = selectedAccountId) => {
    return withDomainSyncState(async () => {
      try {
      let nextDomains: DomainSummary[]
      if (sourceAccounts.length) {
        const result = await syncAccountDomains(sourceAccounts, api.listZones)
        nextDomains = result.domains
        setDomainSyncFailures(result.failures)
        setAccounts((items) => items.map((account) => result.failures.some((failure) => failure.account_id === account.id)
          ? account
          : { ...account, zone_count: result.domains.filter((domain) => domain.account_id === account.id).length }))
      } else {
        nextDomains = await api.listDomains()
        setDomainSyncFailures([])
      }
      setDomains(nextDomains)
      const available = nextDomains.filter((domain) => !accountFilterId || domain.account_id === accountFilterId)
      setSelectedDomainKey((currentKey) => {
        const selected = available.find((domain) => accountDomainKey(domain) === currentKey) ?? available[0]
        return selected ? accountDomainKey(selected) : ''
      })
      if (!available.length) {
        setRecords([])
        setLoading(false)
      }
      return nextDomains
    } catch (refreshError) {
      setError(refreshError instanceof Error ? refreshError.message : '同步域名失败')
      throw refreshError
      }
    }, setDomainSyncing)
  }

  const openCreate = () => {
    setEditingRecord(null)
    setDrawerOpen(true)
  }

  const saveRecord = async (draft: RecordDraft) => {
    if (source.kind === 'none') throw new Error('请先选择可用的域名。')
    if (source.kind === 'account') {
      if (editingRecord) await api.updateAccountRecord(source.accountId, source.zone, editingRecord.id, draft)
      else await api.createAccountRecord(source.accountId, source.zone, draft)
    } else if (editingRecord) {
      await api.updateRecord(source.domain, editingRecord.id, draft)
    } else {
      await api.createRecord(source.domain, draft)
    }
    setNotice(editingRecord ? '解析记录已更新' : '解析记录已新增')
    setRecordRevision((revision) => revision + 1)
    void refreshDomainList().catch(() => {})
    window.setTimeout(() => setNotice(''), 2600)
  }

  const deleteRecord = async (record: DNSRecord) => {
    if (!window.confirm(`确定删除 ${record.type} ${record.name} → ${record.data} 吗？`)) return
    try {
      if (source.kind === 'account') await api.deleteAccountRecord(source.accountId, source.zone, record.id)
      else if (source.kind === 'domain') await api.deleteRecord(source.domain, record.id)
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : '删除失败')
      return
    }
    setNotice('解析记录已删除')
    setRecordRevision((revision) => revision + 1)
    try {
      await refreshDomainList()
    } catch (refreshError) {
      setError(refreshError instanceof Error ? `记录已删除，但域名同步失败：${refreshError.message}` : '记录已删除，但域名同步失败')
    }
    window.setTimeout(() => setNotice(''), 2600)
  }

  const refreshAccounts = async () => {
    const result = await api.listAccounts()
    setAccounts(result)
    const nextFilter = result.some((account) => account.id === selectedAccountId) ? selectedAccountId : ''
    if (nextFilter !== selectedAccountId) setSelectedAccountId(nextFilter)
    await refreshDomainList(result, nextFilter)
  }

  const saveAccount = async (payload: AccountCreate | AccountUpdate) => {
    if (editingAccount) await api.updateAccount(editingAccount.id, payload)
    else if ('provider' in payload) await api.createAccount(payload)
    else throw new Error('新增账号信息不完整。')
    await refreshAccounts()
    setNotice(editingAccount ? '账号已更新' : '账号已保存，可点击“验证连接”检查凭证')
    window.setTimeout(() => setNotice(''), 2600)
  }

  const openAccountDrawer = (account: ProviderAccountSummary | null = null) => {
    setEditingAccount(account)
    setAccountDrawerOpen(true)
  }

  const verifyAccount = async (account: ProviderAccountSummary) => {
    try {
      const updated = await api.verifyAccount(account.id)
      setAccounts((items) => items.map((item) => item.id === updated.id ? updated : item))
      await refreshAccounts()
      setNotice(`“${account.display_name}”验证完成`)
      window.setTimeout(() => setNotice(''), 2600)
    } catch (actionError) { setError(actionError instanceof Error ? actionError.message : '账号验证失败') }
  }

  const deleteAccount = async (account: ProviderAccountSummary) => {
    if (!window.confirm(`确定删除本地账号“${account.display_name}”吗？不会删除云端 DNS 数据。`)) return
    try {
      await api.deleteAccount(account.id)
      await refreshAccounts()
      setNotice('账号已从本地移除')
      window.setTimeout(() => setNotice(''), 2600)
    } catch (actionError) { setError(actionError instanceof Error ? actionError.message : '删除账号失败') }
  }

  const changeSession = async (action: 'mode' | 'logout') => {
    if (pendingAction) return
    setSessionError('')
    setPendingAction(action)
    try {
      if (action === 'logout') {
        await api.logout()
        onSessionChange(null)
      } else if (demoMode && !loginRequired) {
        onDemoExit()
      } else {
        onSessionChange(await api.setDemoMode(!demoMode))
      }
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : '请稍后重试'
      setSessionError(`${action === 'logout' ? '退出登录失败' : '切换工作区失败'}，${message}`)
    } finally {
      setPendingAction(null)
    }
  }

  const headingDescription: Record<ViewKey, string> = {
    overview: '域名、连接与解析，一处掌握。',
    domains: '从域名开始，连接你的每一项服务。',
    records: '让每一个域名，准确抵达。',
    activity: '每一次解析变更，都有迹可循。',
    accounts: demoMode ? '退出演示模式后即可连接 DNS 提供商。' : '连接 DNS 提供商，集中管理你的域名。',
  }
  const connection = accountConnection(selectedAccount?.status)
  const selectedProviderId = selectedDomainInfo?.provider_id ?? selectedAccount?.provider
  const providerName = selectedProviderId ? providerNames.get(selectedProviderId) ?? 'DNS 提供商' : 'DNS 提供商'
  const recordTypes = [...new Set(records.map((record) => record.type))]
  const domainOwnerLabel = (domain: DomainSummary) => {
    const providerId = domain.provider_id ?? (domain.account_id ? accountProviders.get(domain.account_id) : undefined)
    const provider = providerId ? providerNames.get(providerId) : undefined
    const accountName = domain.account_name || (domain.account_id ? accountNames.get(domain.account_id) : undefined)
    return [provider, accountName].filter(Boolean).join(' · ') || provider || 'GoDaddy'
  }
  const domainCards = (items: DomainSummary[]) => items.map((domain) => {
    const state = domainConnection(domain.status)
    return <button className="domain-card" type="button" key={accountDomainKey(domain)} onClick={() => selectDomain(accountDomainKey(domain))}>
      <div className="domain-card-top"><span className="domain-card-icon"><Icon name="globe" size={23} /></span><span className={`status-badge tone-${state.tone}`}><span className="status-dot" />{state.label}</span></div>
      <strong className="domain-card-name">{domain.domain}</strong>
      <span className="domain-card-provider">{domainOwnerLabel(domain)}</span>
      <div className="domain-card-bottom"><span><strong>{domain.record_count}</strong> 条解析记录</span><span className="domain-card-open">管理解析<Icon name="arrow-right" size={16} /></span></div>
    </button>
  })

  return (
    <div className="app-shell">
      <Sidebar
        domains={visibleDomains}
        selectedDomainKey={selectedDomainKey}
        onSelectDomain={selectDomain}
        accounts={accounts}
        selectedAccountId={selectedAccountId}
        onSelectAccount={selectAccount}
        domainCount={visibleDomains.length}
        activeView={page}
        onSelectView={setPage}
      />
      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumbs"><Icon name="overview" size={16} /><span>工作区</span><Icon name="chevron-right" size={14} /><strong>{viewTitles[page]}</strong></div>
          <div className="account">
            <span className={`connection-label tone-${connection.tone}`}><span className="status-dot" />{connection.label}</span>
            <span className="topbar-divider" />
            <span>{selectedAccount?.display_name ?? (accounts.length ? '全部账号' : user?.display_name)}</span>
            <span className="avatar">{(user?.display_name ?? 'D').slice(0, 1)}</span>
            {loginRequired && <button className="logout-button" type="button" disabled={!!pendingAction} onClick={() => void changeSession('logout')}>{pendingAction === 'logout' ? '正在退出…' : '退出登录'}</button>}
          </div>
        </header>
        {demoMode && <div className="demo-banner">
          <div><Icon name="shield" size={18} /><strong>演示模式</strong><span>解析变更仅用于演示，不会影响真实域名。</span></div>
          <button type="button" disabled={!!pendingAction} onClick={() => void changeSession('mode')}>{pendingAction === 'mode' ? '正在退出…' : '退出演示模式'}</button>
        </div>}
        {sessionError && <div className="alert error session-error" role="alert">{sessionError}</div>}

        <div className="page-content">
          <section className={page === 'accounts' ? 'page-heading accounts-heading' : 'page-heading'}>
            <div><h1>{viewTitles[page]}</h1><p>{headingDescription[page]}</p></div>
            {page === 'records' && <button className="primary-button" type="button" onClick={openCreate} disabled={source.kind === 'none'}><Icon name="plus" size={18} />新增记录</button>}
            {page === 'accounts' && !demoMode && <div className="heading-actions"><button className="secondary-button" type="button" disabled={!cloudflareOAuthConfigured} onClick={() => { void api.startCloudflareOAuth() }} title={cloudflareOAuthConfigured ? '通过 Cloudflare 登录授权' : '需要先配置 Cloudflare OAuth 客户端'}><Icon name="globe" size={16} />连接 Cloudflare</button><button className="primary-button" type="button" onClick={() => openAccountDrawer()}><Icon name="plus" size={18} />添加账号</button></div>}
            {page === 'domains' && <div className="heading-actions"><span className="heading-count">共 {visibleDomains.length} 个域名</span><button className="secondary-button refresh-button" type="button" onClick={() => { void refreshDomainList().catch(() => {}) }} disabled={domainSyncing}><Icon name="refresh" size={16} />{domainSyncing ? '同步中' : '同步域名'}</button></div>}
          </section>

          {error && <div className="alert error page-alert" role="alert"><Icon name="info" size={18} /><span>{error}</span><button type="button" onClick={() => setError('')} aria-label="关闭错误提示"><Icon name="close" size={16} /></button></div>}
          {notice && <div className="alert success page-alert" role="status"><Icon name="check" size={18} /><span>{notice}</span></div>}
          {domainSyncFailures.length > 0 && <div className="alert error page-alert" role="status"><Icon name="info" size={18} /><span>部分账号域名同步失败：{domainSyncFailures.map((failure) => `${failure.account_name}（${failure.message}）`).join('；')}</span></div>}

          {page === 'records' && <section className="zone-panel" aria-label="当前域名概况">
            <div className="zone-identity">
              <span className="zone-icon"><Icon name="globe" size={30} /></span>
              <div className="zone-copy"><span className="zone-label">当前管理域名</span><div className="zone-select-wrap"><select value={selectedDomainKey} onChange={(event) => selectDomain(event.target.value)} aria-label="选择域名" disabled={!visibleDomains.length}>{!visibleDomains.length && <option value="">尚未选择域名</option>}{visibleDomains.map((domain) => <option key={accountDomainKey(domain)} value={accountDomainKey(domain)}>{domain.domain}{domain.account_name ? ` · ${domain.account_name}` : ''}</option>)}</select><Icon name="chevron-down" size={18} /></div><span className="zone-provider"><Icon name="server" size={13} />{providerName}<span className="context-dot" />{selectedAccount?.display_name ?? '尚未连接账号'}</span></div>
            </div>
            <div className="zone-record-summary"><span className="zone-record-number">{loading ? '—' : records.length}<small>条解析记录</small></span><div className="type-distribution" aria-label="记录类型分布">{recordTypes.length ? recordTypes.map((type) => <span key={type} className={`distribution-segment type-${type.toLowerCase()}`} style={{ flex: recordTypeCounts[type] }} title={`${type}：${recordTypeCounts[type]} 条`} />) : <span className="distribution-segment" />}</div><span className="zone-types">{recordTypes.length ? recordTypes.join(' / ') : '选择域名后查看记录'}</span></div>
          </section>}

          {page === 'overview' && <>
            <section className="overview-summary" aria-label="DNS 概况">
              <div className="overview-main-stat"><span className="overview-stat-icon"><Icon name="globe" size={27} /></span><div><span>已同步域名</span><strong>{visibleDomains.length}<small>个</small></strong></div></div>
              <div className="overview-stat"><span>已连接账号</span><strong>{accounts.filter((account) => account.status === 'active').length}<small> / {accounts.length}</small></strong></div>
              <div className="overview-stat"><span>当前域名的记录</span><strong>{records.length}<small>条</small></strong></div>
              <div className="overview-stat"><span>账号连接</span><strong className={`connection-text tone-${connection.tone}`}><span className="status-dot" />{connection.label}</strong></div>
            </section>
            <section className="overview-panel"><div className="section-heading"><div><h2>域名工作区</h2><p>选择一个域名，开始管理解析。</p></div><button className="text-button" type="button" onClick={() => setPage('domains')}>全部域名<Icon name="arrow-right" size={16} /></button></div><div className="domain-grid">{domainCards(visibleDomains.slice(0, 3))}</div>{visibleDomains.length === 0 && <div className="empty-state"><Icon name="globe" size={32} /><strong>从连接你的第一个账号开始</strong><span>连接 DNS 提供商后，域名会显示在这里。</span><button className="secondary-button" type="button" onClick={() => setPage('accounts')}>管理账号</button></div>}</section>
            <div className="overview-bottom"><Icon name="shield" size={18} /><span>当前工作区的域名和解析记录按提供商账号独立管理。</span></div>
          </>}

          {page === 'domains' && <section className="domain-grid domain-grid-page" aria-label="域名列表">{domainCards(visibleDomains)}{visibleDomains.length === 0 && <div className="empty-state"><Icon name="globe" size={32} /><strong>{domainSyncing ? '正在同步域名' : '还没有可管理的域名'}</strong><span>{domainSyncing ? '正在读取各账号的域名列表。' : '连接 DNS 提供商账号后，域名会显示在这里。'}</span><button className="secondary-button" type="button" onClick={() => setPage('accounts')}>去管理账号</button></div>}</section>}

          {page === 'records' && <>
            <section className="records-card">
              <div className="records-heading"><div><h2>解析列表</h2><span className="count-badge">{records.length}</span></div><span className={`sync-pill ${error ? 'sync-error' : ''}`}><span className={`status-dot ${loading ? 'is-loading' : ''}`} />{loading ? '正在读取' : error ? '读取失败' : source.kind === 'none' ? '等待选择域名' : '已同步'}</span></div>
              <div className="toolbar">
                <div className="toolbar-left"><label className="search-wrap"><span className="sr-only">搜索主机记录或值</span><Icon name="search" size={18} /><input className="search-input" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索主机记录或记录值…" /></label><div className="filter-wrap"><Icon name="filter" size={16} /><select className="filter-select" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)} aria-label="筛选记录类型"><option value="ALL">全部类型</option><option value="A">A</option><option value="AAAA">AAAA</option><option value="CNAME">CNAME</option><option value="MX">MX</option><option value="TXT">TXT</option><option value="NS">NS</option><option value="SRV">SRV</option><option value="CAA">CAA</option></select><Icon className="select-chevron" name="chevron-down" size={14} /></div></div>
                <button className="secondary-button refresh-button" type="button" onClick={() => setRecordRevision((revision) => revision + 1)} aria-label="刷新解析记录" disabled={loading || source.kind === 'none'}><Icon name="refresh" size={16} />刷新</button>
              </div>
              {loading ? <div className="loading" role="status"><span className="loading-spinner" />正在读取 {selectedDomain || '域名'} 的解析记录…</div> : error ? <div className="empty-state error-state"><Icon name="info" size={30} /><strong>暂时无法读取解析记录</strong><span>请检查账号连接，或点击刷新重新读取。</span></div> : <RecordTable records={filteredRecords} domain={selectedDomain} provider={selectedAccount?.provider} onEdit={(record) => { setEditingRecord(record); setDrawerOpen(true) }} onDelete={deleteRecord} />}
              <div className="table-footer"><span>显示 <strong>{filteredRecords.length}</strong> 条，共 {records.length} 条记录</span><span><Icon name="shield" size={13} />数据来自 {providerName}</span></div>
            </section>
            <div className="workspace-note"><Icon name="info" size={16} /><p>DNS 变更通常需要一段时间传播，缓存时间取决于各记录的 TTL 设置。</p></div>
          </>}

          {page === 'activity' && <section className="records-card">
            <div className="records-heading"><div><Icon name="activity" size={18} /><h2>操作历史</h2></div><span className="section-meta">当前服务运行期间的变更</span></div>
            {activityLoading ? <div className="loading" role="status"><span className="loading-spinner" />正在读取变更记录…</div> : activityError ? <div className="empty-state error-state" role="alert"><Icon name="info" size={30} /><strong>变更记录读取失败</strong><span>{activityError}</span></div> : activity.length ? <div className="activity-table"><div className="activity-heading"><span>操作</span><span>域名</span><span>变化说明</span><span>时间</span><span>结果</span></div>{activity.map((entry) => <div className="activity-row" key={`${entry.id}:${entry.created_at}`}><span className={`activity-kind kind-${entry.action}`}><Icon name={entry.action === 'create' ? 'plus' : entry.action === 'update' ? 'edit' : 'trash'} size={14} />{entry.action === 'create' ? '新增' : entry.action === 'update' ? '更新' : '删除'}</span><strong>{entry.domain}</strong><span data-label="变化说明">{entry.summary}</span><time data-label="时间" dateTime={entry.created_at}>{new Date(entry.created_at).toLocaleString('zh-CN')}</time><span className={`activity-result result-${entry.status}`} data-label="结果">{entry.status === 'success' ? '完成' : '失败'}</span></div>)}</div> : <div className="empty-state"><span className="empty-icon"><Icon name="activity" size={28} /></span><strong>每一次变更，从这里回看</strong><span>新增、编辑或删除解析记录后，操作会显示在这里。</span><button className="secondary-button" type="button" onClick={() => setPage('records')}>查看解析记录<Icon name="arrow-right" size={15} /></button></div>}
          </section>}

          {page === 'accounts' && demoMode && <section className="records-card">
            <div className="records-heading"><h2>演示账号</h2><button className="text-button" type="button" onClick={() => setPage('records')}>查看演示记录<Icon name="arrow-right" size={16} /></button></div>
            <div className="account-empty"><Icon name="accounts" size={28} /><strong>{accounts[0]?.display_name ?? '演示工作区'}</strong><span>演示模式仅使用示例数据，无法添加或编辑提供商账号。</span></div>
          </section>}
          {page === 'accounts' && !demoMode && loginRequired && <div className="demo-entry">
            <button className="text-button" type="button" disabled={!!pendingAction} onClick={() => void changeSession('mode')}>{pendingAction === 'mode' ? '正在进入…' : '进入演示模式'}<Icon name="arrow-right" size={15} /></button>
          </div>}
          {page === 'accounts' && !demoMode && <><section className="records-card account-view-card"><div className="records-heading"><div><h2>已添加的账号</h2><span className="count-badge">{accounts.length}</span></div><span className="section-meta">凭证加密保存</span></div><AccountTable accounts={accounts} providers={providers} onEdit={(account) => openAccountDrawer(account)} onVerify={verifyAccount} onDelete={deleteAccount} /></section><section className="provider-section"><div className="section-heading"><div><h2>DNS 提供商</h2><p>一个工作区，连接你的 DNS 服务。</p></div></div><div className="provider-grid">{providers.map((provider) => <div className={`provider-card ${provider.implemented ? 'is-supported' : ''}`} key={provider.id}><span className={`provider-mark provider-${provider.id}`}><Icon name="globe" size={20} /></span><strong>{provider.name}</strong><span className={`provider-availability ${provider.implemented ? 'available' : ''}`}>{provider.implemented ? '已支持' : '即将支持'}</span></div>)}</div></section></>}
          <footer className="workspace-footer"><span>解析中枢</span><span>让连接井然有序</span></footer>
        </div>
      </main>
      <RecordDrawer open={drawerOpen} record={editingRecord} provider={selectedAccount?.provider ?? selectedDomainInfo?.provider_id ?? 'godaddy'} onClose={() => setDrawerOpen(false)} onSubmit={saveRecord} />
      {!demoMode && <AccountDrawer open={accountDrawerOpen} providers={providers} account={editingAccount} cloudflareOAuthConfigured={cloudflareOAuthConfigured} onClose={() => setAccountDrawerOpen(false)} onOAuthConnect={() => { void api.startCloudflareOAuth() }} onSubmit={saveAccount} />}
    </div>
  )
}

function LoginScreen({ onLogin }: { onLogin: (session: AuthSession) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      const result = await api.login(username.trim(), password)
      onLogin(result)
    } catch (loginError) {
      setError(loginError instanceof Error ? loginError.message : '登录失败，请检查账号和密码')
    } finally {
      setSubmitting(false)
    }
  }

  return <main className="auth-shell">
    <section className="auth-card" aria-labelledby="login-title">
      <div className="auth-brand"><span className="brand-mark"><Icon name="globe" size={22} /></span><div><strong>解析中枢</strong><span>DNS Orchestrator</span></div></div>
      <div className="auth-heading"><span className="auth-kicker">受控工作区</span><h1 id="login-title">登录管理台</h1><p>使用你的工作区账号继续管理域名与解析记录。</p></div>
      <form className="auth-form" onSubmit={submit}>
        <label><span>用户名</span><input value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username" autoFocus required placeholder="输入用户名" /></label>
        <label><span>密码</span><input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" required placeholder="输入密码" /></label>
        {error && <div className="auth-error" role="alert"><Icon name="info" size={16} />{error}</div>}
        <button className="primary-button auth-submit" type="submit" disabled={submitting || !username.trim() || !password}>{submitting ? '正在登录…' : '登录'}</button>
      </form>
      <p className="auth-footnote"><Icon name="shield" size={14} />会话受 HttpOnly Cookie 保护</p>
    </section>
  </main>
}

export default function App() {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [initialPage, setInitialPage] = useState<ViewKey>('records')
  const [demoExited, setDemoExited] = useState(() => {
    try { return sessionStorage.getItem(demoExitKey) === '1' } catch { return false }
  })
  const [checkingSession, setCheckingSession] = useState(true)

  useEffect(() => {
    const expireSession = () => setSession(null)
    window.addEventListener('dns-auth-expired', expireSession)
    let active = true
    api.currentUser()
      .then((result) => { if (active) setSession(result.authenticated ? result : null) })
      .catch(() => { if (active) setSession(null) })
      .finally(() => { if (active) setCheckingSession(false) })
    return () => {
      active = false
      window.removeEventListener('dns-auth-expired', expireSession)
    }
  }, [])

  if (checkingSession) return <main className="auth-shell"><div className="auth-loading" role="status"><span className="loading-spinner" />正在检查登录状态…</div></main>
  if (!session) return <LoginScreen onLogin={(result) => { setInitialPage('records'); setSession(result) }} />
  if (demoExited && session.demo_mode && !session.login_required) return (
    <main className="auth-shell">
      <section className="auth-card" aria-labelledby="demo-exit-title">
        <div className="auth-brand"><span className="brand-mark"><Icon name="logo" size={24} /></span><strong>解析中枢</strong></div>
        <div className="auth-heading"><h1 id="demo-exit-title">已退出演示模式</h1><p>此站点只提供演示工作区。管理真实域名需要登录正式站点。</p></div>
        <button className="primary-button auth-submit" type="button" onClick={() => { rememberDemoExit(false); setDemoExited(false) }}>重新进入演示模式</button>
      </section>
    </main>
  )

  // 模式变化时重新挂载，避免沿用另一工作区的账号、编辑抽屉或解析记录。
  return <Dashboard
    key={session.demo_mode ? 'demo' : 'real'}
    session={session}
    initialPage={initialPage}
    onDemoExit={() => { rememberDemoExit(true); setDemoExited(true) }}
    onSessionChange={(next) => {
      setInitialPage(next && !next.demo_mode ? 'accounts' : 'records')
      setSession(next)
    }}
  />
}
