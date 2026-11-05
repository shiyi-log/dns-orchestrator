import type { ReactNode } from 'react'

export type IconName =
  | 'logo'
  | 'overview'
  | 'globe'
  | 'records'
  | 'activity'
  | 'accounts'
  | 'chevron-right'
  | 'chevron-down'
  | 'plus'
  | 'search'
  | 'refresh'
  | 'edit'
  | 'trash'
  | 'close'
  | 'check'
  | 'arrow-right'
  | 'shield'
  | 'info'
  | 'server'
  | 'external'
  | 'filter'
  | 'arrow-left'

interface IconProps {
  name: IconName
  size?: number
  className?: string
  strokeWidth?: number
}

const shapes: Record<IconName, ReactNode> = {
  logo: <><path d="M7 7.5 10 10m4 4 3 2.5M14 10l3-2.5M7 16.5 10 14" /><circle cx="12" cy="12" r="3" /><rect x="2.5" y="3" width="5" height="4.5" rx="1.2" /><rect x="16.5" y="3" width="5" height="4.5" rx="1.2" /><rect x="2.5" y="16.5" width="5" height="4.5" rx="1.2" /><rect x="16.5" y="16.5" width="5" height="4.5" rx="1.2" /></>,
  overview: <><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></>,
  globe: <><circle cx="12" cy="12" r="9" /><ellipse cx="12" cy="12" rx="4" ry="9" /><path d="M3.5 9h17m-17 6h17" /></>,
  records: <><path d="M9 6h11M9 12h11M9 18h11" /><rect x="3.5" y="4.5" width="3" height="3" rx=".6" /><rect x="3.5" y="10.5" width="3" height="3" rx=".6" /><rect x="3.5" y="16.5" width="3" height="3" rx=".6" /></>,
  activity: <><path d="M3.8 7.3A9 9 0 1 1 3 12M3.5 3.5v4.8h4.8" /><path d="M12 7v5l3 2" /></>,
  accounts: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20v-2a6.5 6.5 0 0 1 13 0v2m.5-15.3a3.5 3.5 0 0 1 0 6.6m2 3.2a5.5 5.5 0 0 1 3.5 5.2V20" /></>,
  'chevron-right': <path d="m9 5 7 7-7 7" />,
  'chevron-down': <path d="m5 9 7 7 7-7" />,
  plus: <path d="M12 5v14M5 12h14" />,
  search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m15.5 15.5 5 5" /></>,
  refresh: <><path d="M20 8a8.5 8.5 0 0 0-14.8-2L3 8m0-5v5h5m-4 8a8.5 8.5 0 0 0 14.8 2L21 16m0 5v-5h-5" /></>,
  edit: <><path d="m14.5 5.5 4 4M4 20l4.5-1 12-12a2.8 2.8 0 0 0-4-4l-12 12L4 20Z" /><path d="M13 20h7" /></>,
  trash: <><path d="M3.5 6.5h17M9 6.5V4h6v2.5M5.5 6.5l1 14h11l1-14M10 10v7m4-7v7" /></>,
  close: <path d="m6 6 12 12M6 18 18 6" />,
  check: <path d="m5 12 4.5 4.5L19 7" />,
  'arrow-right': <path d="M4 12h16m-6-6 6 6-6 6" />,
  shield: <><path d="M12 3 4.5 6v5c0 4.8 3.5 8 7.5 10 4-2 7.5-5.2 7.5-10V6L12 3Z" /><path d="m8.5 11.5 2.5 2.5 4.5-5" /></>,
  info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v6m0-10v.1" /></>,
  server: <><rect x="3" y="3.5" width="18" height="7" rx="1.5" /><rect x="3" y="13.5" width="18" height="7" rx="1.5" /><path d="M7 7h.1m3.9 0h6M7 17h.1m3.9 0h6" /></>,
  external: <><path d="M14 3.5h6.5V10m0-6.5-10 10" /><path d="M10 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V14" /></>,
  filter: <><path d="M4 6h16M7 12h10m-7 6h4" /><circle cx="8" cy="6" r="1.5" fill="currentColor" stroke="none" /><circle cx="15" cy="12" r="1.5" fill="currentColor" stroke="none" /></>,
  'arrow-left': <path d="M20 12H4m6-6-6 6 6 6" />,
}

export default function Icon({ name, size = 18, className, strokeWidth = 1.8 }: IconProps) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {shapes[name]}
    </svg>
  )
}
