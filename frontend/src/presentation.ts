import type { ProviderAccountSummary } from './types'

export type ConnectionTone = 'success' | 'warning' | 'error' | 'neutral'

export interface ConnectionPresentation {
  label: string
  tone: ConnectionTone
}

export function accountConnection(status: ProviderAccountSummary['status'] | undefined): ConnectionPresentation {
  switch (status) {
    case 'active':
      return { label: '已连接', tone: 'success' }
    case 'error':
      return { label: '连接异常', tone: 'error' }
    case 'unknown':
      return { label: '待验证', tone: 'warning' }
    case 'disabled':
      return { label: '已停用', tone: 'neutral' }
    default:
      return { label: '未连接', tone: 'neutral' }
  }
}

export function domainConnection(status: string | undefined): ConnectionPresentation {
  switch (status) {
    case 'active':
      return { label: '正常', tone: 'success' }
    case 'pending':
      return { label: '同步中', tone: 'warning' }
    case 'error':
      return { label: '异常', tone: 'error' }
    default:
      return { label: '状态未知', tone: 'neutral' }
  }
}
