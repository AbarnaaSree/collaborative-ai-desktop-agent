import { useEffect, useMemo, useState } from 'react'
import { Activity, ExternalLink, Play, Plus, Search, Server, Square, Pause, RotateCcw } from 'lucide-react'
import { apiRequest } from '../../api'
import type { Agent, DashboardOverview } from './types'

type LifecycleAction = 'start' | 'pause' | 'resume' | 'stop'

interface ProcessSession {
  id: number
  session_uid: string
  name: string
  agent_type: string
  task_config: { interval_seconds?: number; monitor_cpu?: boolean; monitor_memory?: boolean; monitor_health?: boolean; track_new_processes?: boolean; track_terminated_processes?: boolean }
  result: unknown | null
  agent_id: number | null
  status: string
  created_at: string
  started_at: string | null
  last_activity_at: string | null
  completed_at: string | null
}

interface WebsiteSession {
  id: number
  session_uid: string
  name: string
  agent_type: string
  task_config: { url?: string; interval_seconds?: number; [key: string]: unknown }
  result: unknown | null
  status: string
  created_at: string
  started_at: string | null
  last_activity_at: string | null
  completed_at: string | null
}

interface Incident {
  id: number
  session_id: number
  url: string
  status: 'open' | 'resolved'
  detected_at: string
  last_failure_at: string
  resolved_at: string | null
  failure_count: number
  created_at: string
  updated_at: string
}

interface IncidentSummary {
  total_incidents: number
  open_incidents: number
  resolved_incidents: number
  total_failures: number
  latest_detected_at: string | null
  latest_resolved_at: string | null
}

function dateLabel(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase()
  const tone = ['online', 'running', 'healthy', 'resolved', 'succeeded'].includes(normalized)
    ? 'healthy'
    : ['warning', 'paused', 'pending', 'created'].includes(normalized)
      ? 'warning'
      : ['offline', 'failed', 'critical', 'stopped', 'open'].includes(normalized)
        ? 'critical'
        : 'neutral'
  return <span className={`ops-status-badge is-${tone}`}><i />{status.replaceAll('_', ' ')}</span>
}

function PageState({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: 'neutral' | 'error' }) {
  return <div className={`ops-page-state${tone === 'error' ? ' is-error' : ''}`} role={tone === 'error' ? 'alert' : 'status'}>{children}</div>
}

export function AgentsPage({ agents, selectedAgentId, selectedDashboard, loading, error, onSelectAgent }: {
  agents: Agent[]
  selectedAgentId: number | null
  selectedDashboard: DashboardOverview | null
  loading: boolean
  error: string
  onSelectAgent: (id: number) => void
}) {
  const selected = agents.find((agent) => agent.id === selectedAgentId)
  const selectedMetrics = selectedDashboard?.agent.id === selectedAgentId ? selectedDashboard.metrics : null
  const onlineCount = agents.filter((agent) => agent.status.toLowerCase() === 'online').length

  return <section className="ops-page">
    <div className="ops-page-intro"><div><p className="process-kicker">FLEET INVENTORY</p><h2>Registered agents</h2><p>Review agent connectivity and the latest available system details.</p></div><div className="ops-inline-context"><Server size={16} />{selected?.name ?? 'No agent selected'}</div></div>
    <div className="ops-metric-grid">
      <article className="ops-metric"><span>Agents</span><strong>{agents.length}</strong><small>Visible to this account</small></article>
      <article className="ops-metric"><span>Online</span><strong>{onlineCount}</strong><small>Current reported status</small></article>
      <article className="ops-metric"><span>Selected agent</span><strong className="ops-metric-text">{selected?.name ?? 'None'}</strong><small>{selected ? selected.hostname : 'Select an agent below'}</small></article>
    </div>
    {loading && <PageState>Loading agents…</PageState>}
    {!loading && error && <PageState tone="error">{error}</PageState>}
    {!loading && !error && agents.length === 0 && <PageState>No agents are available for this account.</PageState>}
    {!loading && agents.length > 0 && <div className="ops-agent-layout">
      <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Agent</th><th>Status</th><th>Operating system</th><th>Last heartbeat</th></tr></thead><tbody>
        {agents.map((agent) => <tr key={agent.id} className={selectedAgentId === agent.id ? 'is-selected' : ''}>
          <td><button className="ops-agent-select" type="button" onClick={() => onSelectAgent(agent.id)}><strong>{agent.name}</strong><small>{agent.hostname} · ID {agent.id}</small></button></td>
          <td><StatusBadge status={agent.status} /></td><td>{agent.operating_system || '—'}</td><td>{dateLabel(agent.last_heartbeat)}</td>
        </tr>)}
      </tbody></table></div>
      {selected && <aside className="ops-detail-card"><div className="ops-detail-heading"><div className="ops-detail-icon"><Server size={18} /></div><div><span>SELECTED AGENT</span><h3>{selected.name}</h3></div><StatusBadge status={selected.status} /></div>
        <dl className="ops-detail-list"><div><dt>Agent ID</dt><dd>{selected.id}</dd></div><div><dt>Agent UID</dt><dd className="ops-mono">{selected.agent_uid}</dd></div><div><dt>Hostname</dt><dd>{selected.hostname}</dd></div><div><dt>Operating system</dt><dd>{selected.operating_system || '—'}</dd></div><div><dt>Version</dt><dd>{selected.agent_version || '—'}</dd></div><div><dt>Last heartbeat</dt><dd>{dateLabel(selected.last_heartbeat)}</dd></div>
          {selectedMetrics && <><div><dt>CPU usage</dt><dd>{selectedMetrics.cpu_usage == null ? '—' : `${selectedMetrics.cpu_usage.toFixed(1)}%`}</dd></div><div><dt>Memory usage</dt><dd>{selectedMetrics.memory_usage == null ? '—' : `${selectedMetrics.memory_usage.toFixed(1)}%`}</dd></div><div><dt>Disk usage</dt><dd>{selectedMetrics.disk_usage == null ? '—' : `${selectedMetrics.disk_usage.toFixed(1)}%`}</dd></div><div><dt>Metrics recorded</dt><dd>{dateLabel(selectedMetrics.recorded_at)}</dd></div></>}
        </dl><p className="ops-detail-note">Resource figures are shown when available from the selected agent’s dashboard response.</p>
      </aside>}
    </div>}
  </section>
}

export function SessionsPage({ processSessions, websiteSessions, agents, loading, errors, actionLoading, actionError, actionSuccess, onAction, onCreate }: {
  processSessions: ProcessSession[]
  websiteSessions: WebsiteSession[]
  agents: Agent[]
  loading: boolean
  errors: string[]
  actionLoading: boolean
  actionError: string
  actionSuccess: string
  onAction: (kind: 'process_monitor' | 'website_monitor', uid: string, action: LifecycleAction) => void
  onCreate: (kind: 'process_monitor' | 'website_monitor') => void
}) {
  const [search, setSearch] = useState('')
  const [selectedUid, setSelectedUid] = useState('')
  const sessions = useMemo(() => [
    ...processSessions.map((session) => ({ ...session, kind: 'process_monitor' as const })),
    ...websiteSessions.map((session) => ({ ...session, kind: 'website_monitor' as const })),
  ].sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()), [processSessions, websiteSessions])
  const visible = sessions.filter((session) => `${session.name} ${session.session_uid} ${session.kind} ${session.status}`.toLowerCase().includes(search.toLowerCase()))
  const selected = visible.find((session) => session.session_uid === selectedUid) ?? visible[0]
  const countsAvailable = !loading && errors.length === 0
  const canStart = (status: string) => ['created', 'stopped', 'failed'].includes(status)
  const canPause = (status: string) => status === 'running'
  const canResume = (status: string) => status === 'paused'
  const canStop = (status: string) => ['created', 'running', 'paused'].includes(status)
  const displayActionLoading = actionLoading

  return <section className="ops-page">
    <div className="ops-page-intro"><div><p className="process-kicker">SESSION CONTROL</p><h2>Monitor sessions</h2><p>Review and operate process and website monitoring sessions available to your account.</p></div><div className="ops-button-group"><button className="text-button" type="button" onClick={() => onCreate('process_monitor')}><Plus size={15} /> Process monitor</button><button className="primary-button" type="button" onClick={() => onCreate('website_monitor')}><Plus size={15} /> Website monitor</button></div></div>
    <div className="ops-metric-grid"><article className="ops-metric"><span>Total sessions</span><strong>{countsAvailable ? sessions.length : '—'}</strong><small>Process and website monitors</small></article><article className="ops-metric"><span>Running</span><strong>{countsAvailable ? sessions.filter((item) => item.status === 'running').length : '—'}</strong><small>Current session status</small></article><article className="ops-metric"><span>Paused</span><strong>{countsAvailable ? sessions.filter((item) => item.status === 'paused').length : '—'}</strong><small>Can be resumed</small></article><article className="ops-metric"><span>Types</span><strong className="ops-metric-text">{countsAvailable ? new Set(sessions.map((item) => item.kind)).size : '—'}</strong><small>Session types present</small></article></div>
    {actionError && <PageState tone="error">{actionError}</PageState>}{actionSuccess && <PageState>{actionSuccess}</PageState>}
    {errors.map((error) => <PageState key={error} tone="error">{error}</PageState>)}
    <div className="ops-session-layout">
      <div className="ops-table-panel"><div className="ops-section-toolbar"><div><h3>All sessions</h3><span>{visible.length} shown</span></div><label className="ops-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search name, UID, type or status" aria-label="Search sessions" /></label></div>
        {loading && <PageState>Loading sessions…</PageState>}
        {!loading && sessions.length === 0 && errors.length === 0 && <PageState>No monitor sessions are available. Create one using the existing monitor setup form.</PageState>}
        {!loading && sessions.length > 0 && visible.length === 0 && <PageState>No sessions match this search.</PageState>}
        {!loading && visible.length > 0 && <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Session</th><th>Type</th><th>Agent / target</th><th>Status</th><th>Created</th><th>Last activity</th></tr></thead><tbody>{visible.map((session) => {
          const agent = session.kind === 'process_monitor' ? agents.find((item) => item.id === session.agent_id) : undefined
          const target = session.kind === 'website_monitor' ? session.task_config.url : undefined
          return <tr key={session.session_uid} className={selected?.session_uid === session.session_uid ? 'is-selected' : ''} onClick={() => setSelectedUid(session.session_uid)}><td><button className="ops-agent-select" type="button" onClick={() => setSelectedUid(session.session_uid)}><strong>{session.name}</strong><small className="ops-mono">{session.session_uid}</small></button></td><td>{session.kind === 'process_monitor' ? 'Process monitor' : 'Website monitor'}</td><td>{agent?.name ?? (typeof target === 'string' ? target : '—')}</td><td><StatusBadge status={session.status} /></td><td>{dateLabel(session.created_at)}</td><td>{dateLabel(session.last_activity_at)}</td></tr>
        })}</tbody></table></div>}
      </div>
      {selected && <aside className="ops-detail-card"><div className="ops-detail-heading"><div className="ops-detail-icon"><Activity size={18} /></div><div><span>SESSION DETAILS</span><h3>{selected.name}</h3></div><StatusBadge status={selected.status} /></div>
        <dl className="ops-detail-list"><div><dt>Session UID</dt><dd className="ops-mono">{selected.session_uid}</dd></div><div><dt>Type</dt><dd>{selected.kind === 'process_monitor' ? 'Process monitor' : 'Website monitor'}</dd></div><div><dt>Associated agent</dt><dd>{selected.kind === 'process_monitor' ? agents.find((item) => item.id === selected.agent_id)?.name ?? 'Agent unavailable' : 'Not provided by this session response'}</dd></div><div><dt>Created</dt><dd>{dateLabel(selected.created_at)}</dd></div><div><dt>Started</dt><dd>{dateLabel(selected.started_at)}</dd></div><div><dt>Last activity</dt><dd>{dateLabel(selected.last_activity_at)}</dd></div><div><dt>Completed</dt><dd>{dateLabel(selected.completed_at)}</dd></div><div><dt>Interval</dt><dd>{selected.task_config.interval_seconds == null ? '—' : `${selected.task_config.interval_seconds} seconds`}</dd></div>{selected.kind === 'website_monitor' && typeof selected.task_config.url === 'string' && <div><dt>Target URL</dt><dd className="ops-break-word">{selected.task_config.url}</dd></div>}</dl>
        <div className="ops-action-row">{canStart(selected.status) && <button className="primary-button" disabled={displayActionLoading} onClick={() => onAction(selected.kind, selected.session_uid, 'start')}><Play size={14} /> Start</button>}{canPause(selected.status) && <button className="text-button" disabled={displayActionLoading} onClick={() => onAction(selected.kind, selected.session_uid, 'pause')}><Pause size={14} /> Pause</button>}{canResume(selected.status) && <button className="primary-button" disabled={displayActionLoading} onClick={() => onAction(selected.kind, selected.session_uid, 'resume')}><RotateCcw size={14} /> Resume</button>}{canStop(selected.status) && <button className="ops-stop-button" disabled={displayActionLoading} onClick={() => onAction(selected.kind, selected.session_uid, 'stop')}><Square size={13} /> Stop</button>}</div>
        {displayActionLoading && <p className="ops-detail-note" role="status">Updating session status…</p>}
      </aside>}
    </div>
  </section>
}

export function IncidentsPage({ token, sessions, sessionsLoading, sessionsError, refreshKey }: {
  token: string
  sessions: WebsiteSession[]
  sessionsLoading: boolean
  sessionsError: string
  refreshKey: number
}) {
  const [incidents, setIncidents] = useState<Array<Incident & { session_name: string; session_uid: string }>>([])
  const [summaries, setSummaries] = useState<IncidentSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState<'all' | 'open' | 'resolved'>('all')

  useEffect(() => {
    if (!token || sessionsLoading) return
    let cancelled = false
    async function loadIncidents() {
      setError('')
      if (sessions.length === 0) {
        setIncidents([])
        setSummaries([])
        setLoading(false)
        return
      }
      setLoading(true)
      try {
        const results = await Promise.all(sessions.map(async (session) => {
          const [rows, summary] = await Promise.all([
            apiRequest<Incident[]>(`/sessions/${session.session_uid}/incidents?limit=500&offset=0`, token),
            apiRequest<IncidentSummary>(`/sessions/${session.session_uid}/incident-summary`, token),
          ])
          return { rows: rows.map((incident) => ({ ...incident, session_name: session.name, session_uid: session.session_uid })), summary }
        }))
        if (!cancelled) { setIncidents(results.flatMap((item) => item.rows)); setSummaries(results.map((item) => item.summary)) }
      } catch (reason) {
        if (!cancelled) { setError(reason instanceof Error ? reason.message : 'Failed to load incidents for the available website-monitor sessions.'); setIncidents([]); setSummaries([]) }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    loadIncidents()
    return () => { cancelled = true }
  }, [token, sessions, sessionsLoading, refreshKey])

  const completeSummary = sessions.length > 0 && !sessionsLoading && !sessionsError && !loading && !error && summaries.length === sessions.length
  const total = completeSummary ? summaries.reduce((sum, summary) => sum + summary.total_incidents, 0) : null
  const open = completeSummary ? summaries.reduce((sum, summary) => sum + summary.open_incidents, 0) : null
  const resolved = completeSummary ? summaries.reduce((sum, summary) => sum + summary.resolved_incidents, 0) : null
  const filtered = incidents.filter((incident) => filter === 'all' || incident.status === filter)

  return <section className="ops-page">
    <div className="ops-page-intro"><div><p className="process-kicker">WEBSITE RELIABILITY</p><h2>Incident overview</h2><p>Review incidents reported by your website-monitor sessions.</p></div><div className="ops-inline-context"><ExternalLink size={15} />{sessions.length} website sessions</div></div>
    <div className="ops-metric-grid"><article className="ops-metric"><span>Total incidents</span><strong>{total ?? '—'}</strong><small>{completeSummary ? 'Summary across available sessions' : 'Awaiting complete summaries'}</small></article><article className="ops-metric"><span>Open</span><strong className="ops-critical-text">{open ?? '—'}</strong><small>Requires attention</small></article><article className="ops-metric"><span>Resolved</span><strong className="ops-healthy-text">{resolved ?? '—'}</strong><small>Closed incidents</small></article><article className="ops-metric"><span>Rows loaded</span><strong>{incidents.length}</strong><small>Up to 500 incidents per session</small></article></div>
    {sessionsError && <PageState tone="error">{sessionsError}</PageState>}{sessionsLoading && <PageState>Loading website-monitor sessions…</PageState>}{error && <PageState tone="error">{error}</PageState>}
    {!sessionsLoading && !sessionsError && sessions.length === 0 && <PageState>No website-monitor sessions are available, so there are no session-scoped incidents to display.</PageState>}
    {!sessionsLoading && !sessionsError && sessions.length > 0 && <div className="ops-table-panel"><div className="ops-section-toolbar"><div><h3>Incident records</h3><span>Scoped to {sessions.length} website-monitor sessions</span></div><div className="ops-filter-group" role="group" aria-label="Filter incidents">{(['all', 'open', 'resolved'] as const).map((value) => <button key={value} type="button" className={filter === value ? 'is-active' : ''} onClick={() => setFilter(value)}>{value[0].toUpperCase() + value.slice(1)}</button>)}</div></div>
      {loading && <PageState>Loading incidents…</PageState>}{!loading && !error && filtered.length === 0 && <PageState>{incidents.length === 0 ? 'No incidents were returned for these sessions.' : `No ${filter} incidents were returned.`}</PageState>}
      {!loading && filtered.length > 0 && <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Status</th><th>Affected URL</th><th>Session</th><th>Failures</th><th>First occurrence</th><th>Last occurrence</th><th>Resolved</th></tr></thead><tbody>{filtered.map((incident) => <tr key={`${incident.session_uid}-${incident.id}`}><td><StatusBadge status={incident.status} /></td><td className="ops-break-word">{incident.url}</td><td><strong>{incident.session_name}</strong><small className="ops-mono">{incident.session_uid}</small></td><td>{incident.failure_count}</td><td>{dateLabel(incident.detected_at)}</td><td>{dateLabel(incident.last_failure_at)}</td><td>{dateLabel(incident.resolved_at)}</td></tr>)}</tbody></table></div>}
      <p className="ops-table-note">Incident rows are fetched from each authorized website-monitor session with the existing maximum of 500 records per session. Summary totals appear only after every session summary loads.</p>
    </div>}
  </section>
}
