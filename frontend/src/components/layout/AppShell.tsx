import { useState, type ReactNode } from 'react'
import {
  Activity,
  Bell,
  Bot,
  ChartNoAxesCombined,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Cpu,
  FileClock,
  Gauge,
  Globe2,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Server,
  Settings,
  ShieldCheck,
  Sparkles,
  Users,
  UserRound,
  X,
  type LucideIcon,
} from 'lucide-react'
import './AppShell.css'

export interface ShellAgent {
  id: number
  name: string
  hostname: string
  status: string
}

interface AppShellProps {
  activePage: string
  agents: ShellAgent[]
  selectedAgentId: number | null
  onNavigate: (page: string) => void
  onSelectAgent: (agentId: number | null) => void
  onLogout: () => void
  sidebarCollapsed: boolean
  onSidebarCollapsedChange: (collapsed: boolean) => void
  children: ReactNode
}

type NavigationItem = {
  id: string
  label: string
  page?: string
  icon: LucideIcon
  comingSoon?: boolean
}

const groups: { label: string; items: NavigationItem[] }[] = [
  {
    label: 'Overview',
    items: [{ id: 'dashboard', label: 'Dashboard', page: 'Overview', icon: LayoutDashboard }],
  },
  {
    label: 'Monitoring',
    items: [
      { id: 'agents', label: 'Agents', page: 'Agents', icon: Server },
      { id: 'health', label: 'System Health', page: 'Health Monitor', icon: Gauge },
      { id: 'processes', label: 'Processes', page: 'Processes', icon: Cpu },
      { id: 'process-monitor', label: 'Process Monitor', page: 'Process Monitor', icon: Activity },
      { id: 'website-monitor', label: 'Website Monitor', page: 'Website Monitor', icon: Globe2 },
      { id: 'incidents', label: 'Incidents', page: 'Incidents', icon: Bell },
    ],
  },
  {
    label: 'Operations',
    items: [
      { id: 'sessions', label: 'Sessions', page: 'Sessions', icon: FileClock },
      { id: 'process-control', label: 'Process Control', page: 'Processes', icon: ShieldCheck },
    ],
  },
  {
    label: 'Insights',
    items: [
      { id: 'activity', label: 'Activity Logs', page: 'Activity Logs', icon: FileClock },
      { id: 'reports', label: 'Reports', page: 'Reports', icon: ChartNoAxesCombined },
    ],
  },
  {
    label: 'Workspace',
    items: [
      { id: 'teams', label: 'Teams', page: 'Teams', icon: Users },
      { id: 'approvals', label: 'Approvals', page: 'Approvals', icon: ShieldCheck },
      { id: 'notifications', label: 'Notifications', page: 'Notifications', icon: Bell },
      { id: 'capabilities', label: 'Capability Registry', page: 'Capability Registry', icon: CircleHelp },
    ],
  },
  {
    label: 'AI',
    items: [{ id: 'assistant', label: 'AI Assistant', page: 'AI Assistant', icon: Sparkles }],
  },
  {
    label: 'Account',
    items: [
      { id: 'profile', label: 'Profile', page: 'Profile', icon: UserRound },
      { id: 'settings', label: 'Settings', page: 'Settings', icon: Settings },
    ],
  },
]

const pageTitles: Record<string, string> = {
  Overview: 'Dashboard',
  'Health Monitor': 'System Health',
  Profile: 'Account',
}

function defaultNavigationId(activePage: string): string {
  for (const group of groups) {
    const match = group.items.find((item) => item.page === activePage)
    if (match) return match.id
  }
  return 'dashboard'
}

function getStatusClass(status: string | undefined): string {
  const normalized = status?.toLowerCase() ?? ''
  if (normalized === 'online' || normalized === 'healthy') return 'is-healthy'
  if (normalized === 'warning' || normalized === 'degraded') return 'is-warning'
  if (normalized === 'offline' || normalized === 'critical' || normalized === 'unhealthy') return 'is-critical'
  return 'is-neutral'
}

export default function AppShell({
  activePage,
  agents,
  selectedAgentId,
  onNavigate,
  onSelectAgent,
  onLogout,
  sidebarCollapsed,
  onSidebarCollapsedChange,
  children,
}: AppShellProps) {
  const [mobileOpen, setMobileOpen] = useState(false)
  const [accountMenuOpen, setAccountMenuOpen] = useState(false)
  const [selectedNavigationId, setSelectedNavigationId] = useState(() =>
    defaultNavigationId(activePage),
  )
  const selectedAgent = agents.find((agent) => agent.id === selectedAgentId)
  const selectedNavigation = groups
    .flatMap((group) => group.items)
    .find((item) => item.id === selectedNavigationId && item.page === activePage)
  const currentNavigationId = selectedNavigation?.id ?? defaultNavigationId(activePage)
  const title = pageTitles[activePage] ?? activePage

  function navigate(item: NavigationItem) {
    if (!item.page || item.comingSoon) return
    setSelectedNavigationId(item.id)
    onNavigate(item.page)
    setMobileOpen(false)
  }

  return (
    <div className={`app-shell${sidebarCollapsed ? ' is-collapsed' : ''}${mobileOpen ? ' mobile-nav-open' : ''}`}>
      {mobileOpen && (
        <button
          className="shell-backdrop"
          type="button"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <aside className="shell-sidebar" aria-label="Main navigation">
        <div className="shell-brand">
          <div className="shell-brand-mark"><Bot size={19} strokeWidth={1.8} /></div>
          <div className="shell-brand-copy">
            <strong>Orbit</strong>
            <span>Desktop Agent</span>
          </div>
          <button
            className="shell-collapse-button"
            type="button"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-pressed={sidebarCollapsed}
            onClick={() => onSidebarCollapsedChange(!sidebarCollapsed)}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
          <button
            className="shell-mobile-close"
            type="button"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          >
            <X size={18} />
          </button>
        </div>

        <nav className="shell-navigation">
          {groups.map((group) => (
            <section className="shell-nav-group" key={group.label}>
              <h2 className="shell-nav-label">{group.label}</h2>
              {group.items.map((item) => {
                const Icon = item.icon
                const isActive = currentNavigationId === item.id
                return (
                  <button
                    className={`shell-nav-item${isActive ? ' is-active' : ''}${item.comingSoon ? ' is-disabled' : ''}`}
                    type="button"
                    key={item.id}
                    onClick={() => navigate(item)}
                    disabled={item.comingSoon}
                    aria-current={isActive ? 'page' : undefined}
                    title={sidebarCollapsed ? `${item.label}${item.comingSoon ? ' — Coming soon' : ''}` : undefined}
                  >
                    <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                    <span className="shell-nav-item-label">{item.label}</span>
                    {item.comingSoon && <span className="shell-soon-badge">Soon</span>}
                  </button>
                )
              })}
            </section>
          ))}
        </nav>

        <div className="shell-sidebar-footer">
          <div className="shell-sidebar-agent" title={selectedAgent?.name ?? 'No agent selected'}>
            <span className={`shell-status-dot ${getStatusClass(selectedAgent?.status)}`} />
            <div className="shell-sidebar-agent-copy">
              <strong>{selectedAgent?.name ?? 'No agent selected'}</strong>
              <span>{selectedAgent?.status ?? 'Agent status unavailable'}</span>
            </div>
          </div>
          <span className="shell-sidebar-caption">Collaborative AI Platform</span>
        </div>
      </aside>

      <div className="shell-main">
        <header className="shell-topbar">
          <div className="shell-topbar-leading">
            <button
              className="shell-menu-button"
              type="button"
              aria-label="Open navigation"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={19} />
            </button>
            <div className="shell-page-identity">
              <span>Workspace</span>
              <ChevronRight size={14} aria-hidden="true" />
              <strong>{title}</strong>
            </div>
          </div>

          <div className="shell-topbar-actions">
            {activePage !== 'AI Assistant' && (
              <label className="shell-agent-select-wrap">
                <span className={`shell-status-dot shell-agent-select-status ${getStatusClass(selectedAgent?.status)}`} />
                <select
                  aria-label="Select desktop agent"
                  value={selectedAgentId ?? ''}
                  onChange={(event) => onSelectAgent(event.target.value ? Number(event.target.value) : null)}
                  disabled={agents.length === 0}
                >
                  {agents.length === 0 ? (
                    <option value="">No agents available</option>
                  ) : agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>{agent.name} · {agent.hostname}</option>
                  ))}
                </select>
                <ChevronDown size={14} aria-hidden="true" />
              </label>
            )}
            <div className="shell-account-wrap">
              <button
                className="shell-account-button"
                type="button"
                aria-label="Account actions"
                aria-expanded={accountMenuOpen}
                onClick={() => setAccountMenuOpen((open) => !open)}
              >
                <UserRound size={17} />
                <span>Account</span>
                <ChevronDown size={14} />
              </button>
              {accountMenuOpen && (
                <div className="shell-account-menu">
                  <button type="button" onClick={() => { setAccountMenuOpen(false); onLogout() }}>
                    <LogOut size={15} />
                    Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>
        <div className="shell-content">{children}</div>
      </div>
    </div>
  )
}
