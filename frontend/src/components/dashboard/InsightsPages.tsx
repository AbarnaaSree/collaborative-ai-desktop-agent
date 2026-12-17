import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Activity, Bot, Check, Clock3, Cpu, Database, HardDrive, RefreshCw, Search, Send, ShieldCheck, UserRound } from 'lucide-react'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ActivityLog, Agent, ResourceMetric } from './types'

function dateTime(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function timeLabel(value: string | null | undefined) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function PageState({ children, tone = 'neutral' }: { children: string; tone?: 'neutral' | 'error' }) {
  return <div className={`insight-state${tone === 'error' ? ' is-error' : ''}`} role={tone === 'error' ? 'alert' : 'status'}>{children}</div>
}

function ActivityTypeBadge({ eventType }: { eventType: string }) {
  return <span className="insight-event-type"><Activity size={12} />{eventType.replaceAll('_', ' ')}</span>
}

export function ActivityLogsPage({ agent, activities, loading, error, onRefresh }: {
  agent: Agent | undefined
  activities: ActivityLog[]
  loading: boolean
  error: string
  onRefresh: () => void
}) {
  const [search, setSearch] = useState('')
  const filtered = activities.filter((item) => `${item.event_type} ${item.message}`.toLowerCase().includes(search.trim().toLowerCase()))

  return <section className="insights-page">
    <div className="insight-panel">
      <div className="insight-panel-heading"><div><p className="process-kicker">AGENT EVENT HISTORY</p><h2>Activity Logs</h2><p>Recent events recorded for the selected desktop agent.</p></div><button className="text-button insight-refresh" type="button" onClick={onRefresh} disabled={loading}><RefreshCw size={14} />{loading ? 'Refreshing…' : 'Refresh activity'}</button></div>
      <div className="insight-context-row"><div><span>SELECTED AGENT</span><strong>{agent?.name ?? 'No agent selected'}</strong>{agent && <small>{agent.hostname} · Agent ID {agent.id}</small>}</div><div className="insight-context-count"><strong>{loading || error ? '—' : activities.length}</strong><span>{activities.length === 100 ? 'Events loaded · maximum 100' : 'Events returned'}</span></div></div>
      <div className="insight-list-toolbar"><h3>Event stream</h3><label className="insight-search"><Search size={14} /><input aria-label="Search activity by event type or description" placeholder="Search event type or description" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
      {loading ? <PageState>Loading activity history…</PageState> : error ? <PageState tone="error">{error}</PageState> : !agent ? <PageState>Select an agent to load activity history.</PageState> : filtered.length === 0 ? <PageState>{activities.length ? 'No activity matches this search.' : 'No activity has been recorded for this agent.'}</PageState> : (
        <div className="insight-table-wrap"><table className="insight-table"><thead><tr><th>Event</th><th>Type</th><th>Agent</th><th>Timestamp</th></tr></thead><tbody>{filtered.map((item) => <tr key={item.id}><td className="insight-description">{item.message}</td><td><ActivityTypeBadge eventType={item.event_type} /></td><td>{agent.name}<small>Agent ID {item.agent_id}</small></td><td className="insight-timestamp">{dateTime(item.created_at)}</td></tr>)}</tbody></table></div>
      )}
    </div>
  </section>
}

function MetricCard({ title, value, subtitle, icon: Icon, tone }: { title: string; value: string; subtitle: string; icon: typeof Cpu; tone: string }) {
  return <article className="insight-metric-card"><div className={`insight-metric-icon ${tone}`}><Icon size={17} /></div><div className="insight-metric-copy"><span>{title}</span><strong>{value}</strong><small>{subtitle}</small></div></article>
}

export function ReportsPage({ agent, metricsHistory, activities, alertCount, loadingMetrics, metricsError, loadingActivity, activityError }: {
  agent: Agent | undefined
  metricsHistory: ResourceMetric[]
  activities: ActivityLog[]
  alertCount: number | null
  loadingMetrics: boolean
  metricsError: string
  loadingActivity: boolean
  activityError: string
}) {
  const samples = metricsHistory.filter((item) => item.agent_id === agent?.id)
  const recentActivity = activities.filter((item) => item.agent_id === agent?.id).slice(0, 10)
  const average = (key: 'cpu_usage' | 'memory_usage' | 'disk_usage') => samples.length ? samples.reduce((sum, item) => sum + item[key], 0) / samples.length : null
  const cpu = average('cpu_usage')
  const memory = average('memory_usage')
  const disk = average('disk_usage')
  const firstSample = samples[0]
  const lastSample = samples[samples.length - 1]
  const rangeLabel = firstSample && lastSample
    ? `${timeLabel(firstSample.recorded_at)} — ${timeLabel(lastSample.recorded_at)}`
    : 'No recorded time range'
  const eventTypes = useMemo(() => new Set(recentActivity.map((item) => item.event_type)).size, [recentActivity])

  return <section className="insights-page reports-insights">
    <div className="insight-report-context"><div><span>REPORT CONTEXT</span><strong>{agent?.name ?? 'No agent selected'}</strong><small>{agent ? `${agent.hostname} · latest ${samples.length} available metric samples` : 'Select an agent to view reports'}</small></div><div className="insight-report-range"><Clock3 size={14} /><span>{rangeLabel}</span></div></div>
    <div className="insight-metric-grid">
      <MetricCard title="Average CPU" value={loadingMetrics || metricsError ? '—' : cpu === null ? '—' : `${cpu.toFixed(1)}%`} subtitle={loadingMetrics ? 'Loading samples' : `${samples.length} samples · CPU utilization`} icon={Cpu} tone="cpu" />
      <MetricCard title="Average memory" value={loadingMetrics || metricsError ? '—' : memory === null ? '—' : `${memory.toFixed(1)}%`} subtitle={loadingMetrics ? 'Loading samples' : `${samples.length} samples · memory utilization`} icon={Database} tone="memory" />
      <MetricCard title="Average disk" value={loadingMetrics || metricsError ? '—' : disk === null ? '—' : `${disk.toFixed(1)}%`} subtitle={loadingMetrics ? 'Loading samples' : `${samples.length} samples · disk utilization`} icon={HardDrive} tone="disk" />
      <MetricCard title="Health alerts" value={alertCount === null ? '—' : String(alertCount)} subtitle="Warning and critical processes" icon={ShieldCheck} tone="alerts" />
    </div>

    <section className="insight-panel">
      <div className="insight-panel-heading"><div><p className="process-kicker">RESOURCE HISTORY</p><h2>Utilization over time</h2><p>CPU, memory and disk usage from the selected agent’s recorded samples.</p></div>{!loadingMetrics && !metricsError && samples.length > 0 && <span className="insight-sample-count">{samples.length} samples · {rangeLabel}</span>}</div>
      {loadingMetrics ? <PageState>Loading resource history…</PageState> : metricsError ? <PageState tone="error">{metricsError}</PageState> : !agent ? <PageState>Select an agent to view resource history.</PageState> : samples.length === 0 ? <PageState>No resource history is available for this agent.</PageState> : (
        <div className="insight-chart-wrap"><ResponsiveContainer width="100%" height="100%"><LineChart data={samples} margin={{ top: 12, right: 12, bottom: 4, left: 4 }}>
          <CartesianGrid stroke="#273341" strokeDasharray="3 5" vertical={false} />
          <XAxis dataKey="recorded_at" tickFormatter={timeLabel} minTickGap={32} tick={{ fill: '#8492a4', fontSize: 10 }} axisLine={{ stroke: '#344152' }} tickLine={false} />
          <YAxis domain={[0, 'auto']} tickFormatter={(value: number) => `${value}%`} width={48} tick={{ fill: '#8492a4', fontSize: 10 }} axisLine={false} tickLine={false} />
          <Tooltip labelFormatter={(value) => dateTime(String(value))} formatter={(value) => [`${Number(value).toFixed(1)}%`]} contentStyle={{ background: '#151c26', border: '1px solid #344152', borderRadius: 7, color: '#e7edf5', fontSize: 11 }} />
          <Legend verticalAlign="top" align="right" height={32} iconType="circle" wrapperStyle={{ color: '#b7c1ce', fontSize: 11 }} />
          <Line type="monotone" dataKey="cpu_usage" name="CPU" stroke="#a98aff" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          <Line type="monotone" dataKey="memory_usage" name="Memory" stroke="#55a8ff" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          <Line type="monotone" dataKey="disk_usage" name="Disk" stroke="#54d6a0" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
        </LineChart></ResponsiveContainer></div>
      )}
    </section>

    <div className="insight-report-grid">
      <section className="insight-panel"><div className="insight-panel-heading"><div><p className="process-kicker">LATEST SAMPLES</p><h2>Recent resource metrics</h2><p>Newest recorded readings, with backend units.</p></div></div>
        {loadingMetrics ? <PageState>Loading metrics…</PageState> : metricsError ? <PageState tone="error">{metricsError}</PageState> : !agent ? <PageState>Select an agent to view metrics.</PageState> : samples.length === 0 ? <PageState>No metric samples are available.</PageState> : <div className="insight-table-wrap"><table className="insight-table"><thead><tr><th>Recorded at</th><th>CPU</th><th>Memory</th><th>Disk</th></tr></thead><tbody>{[...samples].reverse().slice(0, 10).map((sample) => <tr key={sample.id}><td>{dateTime(sample.recorded_at)}</td><td>{sample.cpu_usage.toFixed(1)}%</td><td>{sample.memory_usage.toFixed(1)}%</td><td>{sample.disk_usage.toFixed(1)}%</td></tr>)}</tbody></table></div>}
      </section>
      <section className="insight-panel"><div className="insight-panel-heading"><div><p className="process-kicker">ACTIVITY SUMMARY</p><h2>Recent activity</h2><p>Latest events returned for this agent.</p></div><span className="insight-sample-count">{loadingActivity || activityError ? '—' : recentActivity.length} events · {loadingActivity || activityError ? '—' : eventTypes} types</span></div>
        {loadingActivity ? <PageState>Loading recent activity…</PageState> : activityError ? <PageState tone="error">{activityError}</PageState> : !agent ? <PageState>Select an agent to view recent activity.</PageState> : recentActivity.length === 0 ? <PageState>No recent activity is available.</PageState> : <div className="insight-activity-list">{recentActivity.map((item) => <article key={item.id}><ActivityTypeBadge eventType={item.event_type} /><div><p>{item.message}</p><small>{dateTime(item.created_at)}</small></div></article>)}</div>}
      </section>
    </div>
  </section>
}

export interface AssistantMessage { role: 'user' | 'assistant'; content: string }

export function AssistantPage({ messages, input, loading, error, failedMessage, canRetry, serviceState, model, onInputChange, onSend, onRetry }: {
  messages: AssistantMessage[]
  input: string
  loading: boolean
  error: string
  failedMessage: string
  canRetry: boolean
  serviceState: 'unchecked' | 'checking' | 'responded' | 'failed'
  model: string | null
  onInputChange: (value: string) => void
  onSend: (message?: string, isRetry?: boolean) => void
  onRetry: () => void
}) {
  const conversationEndRef = useRef<HTMLDivElement>(null)
  const statusLabel = serviceState === 'checking' ? 'Request in progress' : serviceState === 'responded' ? `Last response received${model ? ` · ${model}` : ''}` : serviceState === 'failed' ? 'Last request failed' : 'Availability not checked'
  const suggestions = [
    'Summarize my agents.',
    'What are the current system resource readings?',
    'Show recent monitoring activity.',
    'Explain my current open website incidents.',
    'Summarize my active sessions.',
    'Summarize my unread notifications.',
  ]

  useEffect(() => { conversationEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages, loading, error])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSend()
  }

  return <section className="insights-page assistant-workspace">
    <div className="assistant-workspace-header"><div><p className="process-kicker">OPERATIONS COPILOT</p><h2>AI Assistant</h2><p>Ask questions about the authenticated platform data available to the assistant.</p></div><div className="assistant-status-stack"><span className="assistant-readonly"><ShieldCheck size={13} />Read-only</span><span className={`assistant-availability is-${serviceState}`}><i />{statusLabel}</span></div></div>
    <div className="assistant-chat-panel">
      <div className="assistant-conversation" aria-live="polite" aria-busy={loading}>
        {messages.length === 0 ? <div className="assistant-welcome"><div className="assistant-welcome-icon"><Bot size={21} /></div><span className="assistant-welcome-kicker">PLATFORM CONTEXT</span><h3>What would you like to understand?</h3><p>The assistant can answer from available agent, metric, activity, session, incident, and notification context. It cannot change platform data.</p><div className="assistant-suggestions">{suggestions.map((prompt) => <button key={prompt} type="button" disabled={loading} onClick={() => onSend(prompt)}>{prompt}</button>)}</div></div> : <div className="assistant-message-list">{messages.map((message, index) => <article key={`${index}-${message.role}`} className={`assistant-message is-${message.role}`}><div className="assistant-message-avatar">{message.role === 'user' ? <UserRound size={15} /> : <Bot size={15} />}</div><div className="assistant-message-body"><div className="assistant-message-meta"><strong>{message.role === 'user' ? 'You' : 'Operations Assistant'}</strong><span>{message.role === 'assistant' ? <><Check size={11} />Read-only response</> : 'Prompt'}</span></div><div className="assistant-message-content">{message.role === 'assistant' ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown> : message.content}</div></div></article>)}
          {loading && <div className="assistant-pending" role="status"><span className="assistant-spinner" />Preparing a response from available platform context…</div>}
          <div ref={conversationEndRef} />
        </div>}
      </div>
      {error && <div className="assistant-error" role="alert"><span>{error}</span>{canRetry && failedMessage && <button type="button" onClick={onRetry} disabled={loading}>Retry request</button>}</div>}
      <form className="assistant-composer" onSubmit={submit}><label className="assistant-input-label" htmlFor="assistant-message">Message</label><textarea id="assistant-message" value={input} onChange={(event) => onInputChange(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); if (input.trim() && !loading) onSend() } }} placeholder="Ask about agents, metrics, activity, sessions, incidents, or notifications…" rows={3} disabled={loading} /><div className="assistant-composer-footer"><span>Enter to send · Shift + Enter for a new line</span><button className="primary-button" type="submit" disabled={!input.trim() || loading}><Send size={14} />{loading ? 'Sending…' : 'Send message'}</button></div></form>
    </div>
    <p className="assistant-security-note"><ShieldCheck size={13} />The assistant uses read-only platform context and cannot perform agent or session control actions.</p>
  </section>
}
