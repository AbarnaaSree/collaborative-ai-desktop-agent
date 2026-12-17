import {
  Activity,
  Cpu,
  HardDrive,
  MemoryStick,
  RefreshCw,
  Rows3,
} from 'lucide-react'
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
import HealthBadge from '../ui/HealthBadge'
import MetricCard from '../ui/MetricCard'
import type { ActivityLog, Agent, DashboardOverview, DashboardProcess, ResourceMetric } from './types'

interface DashboardPageProps {
  agent: Agent | null
  overview: DashboardOverview | null
  metricsHistory: ResourceMetric[]
  activities: ActivityLog[]
  loadingDashboard: boolean
  loadingMetricsHistory: boolean
  metricsHistoryError: string
  loadingActivity: boolean
  activityError: string
  healthyCount: number
  warningCount: number
  criticalCount: number
  onRefresh: () => void
  onViewProcesses: () => void
  onViewActivity: () => void
  onOpenProcess: (process: DashboardProcess) => void
}

function formatDateTime(value: string | null | undefined): string | null {
  if (!value) return null
  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
  const date = new Date(hasTimezone ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? null : date.toLocaleString()
}

function formatBytes(bytes: number | null | undefined): string | null {
  if (bytes == null || !Number.isFinite(bytes)) return null
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024).toFixed(1)} KB`
}

function formatTime(value: string): string {
  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
  const date = new Date(hasTimezone ? value : `${value}Z`)
  return Number.isNaN(date.getTime())
    ? ''
    : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function StatusPill({ status }: { status: string }) {
  const normalized = status.toLowerCase()
  const tone = normalized === 'online' ? 'healthy' : normalized === 'offline' ? 'critical' : 'neutral'
  return <span className={`dashboard-status-pill ${tone}`}><span />{status}</span>
}

function AgentFact({ label, value }: { label: string; value?: string | null }) {
  if (!value) return null
  return <div className="dashboard-agent-fact"><span>{label}</span><strong>{value}</strong></div>
}

export default function DashboardPage({
  agent,
  overview,
  metricsHistory,
  activities,
  loadingDashboard,
  loadingMetricsHistory,
  metricsHistoryError,
  loadingActivity,
  activityError,
  healthyCount,
  warningCount,
  criticalCount,
  onRefresh,
  onViewProcesses,
  onViewActivity,
  onOpenProcess,
}: DashboardPageProps) {
  const metrics = overview?.metrics
  const processCount = overview?.process_count
  const chartData = agent ? metricsHistory.filter((item) => item.agent_id === agent.id) : []
  const agentActivities = agent ? activities.filter((item) => item.agent_id === agent.id) : []
  const sampleTime = formatDateTime(metrics?.recorded_at ?? chartData.at(-1)?.recorded_at)
  const usedMemory = metrics?.memory_total != null && metrics.memory_available != null
    ? formatBytes(metrics.memory_total - metrics.memory_available)
    : null
  const totalMemory = formatBytes(metrics?.memory_total)
  const usedDisk = metrics?.disk_total != null && metrics.disk_free != null
    ? formatBytes(metrics.disk_total - metrics.disk_free)
    : null
  const totalDisk = formatBytes(metrics?.disk_total)

  return (
    <div className="dashboard-overview">
      <section className="dashboard-agent-panel" aria-label="Selected agent status">
        <div className="dashboard-agent-identity">
          <div className="dashboard-agent-icon"><Activity size={19} /></div>
          <div className="dashboard-agent-copy">
            <span className="dashboard-section-kicker">SELECTED AGENT</span>
            <h2>{agent?.name ?? 'No agent selected'}</h2>
            {agent && <p>{agent.hostname}</p>}
          </div>
        </div>
        {agent ? (
          <>
            <StatusPill status={agent.status} />
            <div className="dashboard-agent-facts">
              <AgentFact label="Last heartbeat" value={formatDateTime(agent.last_heartbeat)} />
              <AgentFact label="Operating system" value={agent.operating_system} />
              <AgentFact label="Agent ID" value={String(agent.id)} />
              <AgentFact label="Identifier" value={agent.agent_uid} />
            </div>
          </>
        ) : (
          <p className="dashboard-muted">Choose an agent from the header to see its current status.</p>
        )}
      </section>

      <section className="metric-grid dashboard-metric-grid" aria-label="Current system metrics">
        <MetricCard
          title="CPU Usage"
          value={metrics?.cpu_usage != null ? `${metrics.cpu_usage.toFixed(1)}%` : '—'}
          change={sampleTime ? `Sample · ${sampleTime}` : 'No current sample'}
          icon={<Cpu size={17} />}
          color="purple"
        />
        <MetricCard
          title="Memory Usage"
          value={metrics?.memory_usage != null ? `${metrics.memory_usage.toFixed(1)}%` : '—'}
          change={usedMemory && totalMemory ? `${usedMemory} used of ${totalMemory}` : sampleTime ? `Sample · ${sampleTime}` : 'No current sample'}
          icon={<MemoryStick size={17} />}
          color="blue"
        />
        <MetricCard
          title="Disk Usage"
          value={metrics?.disk_usage != null ? `${metrics.disk_usage.toFixed(1)}%` : '—'}
          change={usedDisk && totalDisk ? `${usedDisk} used of ${totalDisk}` : sampleTime ? `Sample · ${sampleTime}` : 'No current sample'}
          icon={<HardDrive size={17} />}
          color="orange"
        />
        <MetricCard
          title="Active Processes"
          value={processCount != null ? String(processCount) : '—'}
          change={overview ? 'Reported by agent' : 'No current snapshot'}
          icon={<Rows3 size={17} />}
          color="green"
        />
      </section>

      <div className="dashboard-content-grid dashboard-trends-grid">
        <section className="panel dashboard-panel dashboard-resource-panel">
          <div className="dashboard-panel-heading">
            <div>
              <span className="dashboard-section-kicker">PERFORMANCE</span>
              <h2>Resource history</h2>
              <p>CPU, memory and disk from the latest recorded samples.</p>
            </div>
            <div className="dashboard-panel-actions">
              {sampleTime && <span className="dashboard-freshness">Latest sample · {sampleTime}</span>}
              <button className="text-button dashboard-refresh-button" type="button" onClick={onRefresh}>
                <RefreshCw size={14} /> Refresh
              </button>
            </div>
          </div>
          {loadingMetricsHistory ? (
            <div className="dashboard-state" role="status"><span className="dashboard-loader" />Loading resource history…</div>
          ) : metricsHistoryError ? (
            <div className="dashboard-state dashboard-state-error" role="alert">{metricsHistoryError}</div>
          ) : chartData.length === 0 ? (
            <div className="dashboard-state">No resource history is available for this agent yet.</div>
          ) : (
            <div className="dashboard-chart-wrap">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 10, right: 12, bottom: 2, left: -12 }}>
                  <CartesianGrid stroke="#263344" strokeDasharray="3 5" vertical={false} />
                  <XAxis dataKey="recorded_at" tickFormatter={(value) => formatTime(String(value))} tick={{ fill: '#8290a4', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#334154' }} minTickGap={24} />
                  <YAxis domain={[0, 100]} unit="%" width={42} tick={{ fill: '#8290a4', fontSize: 10 }} tickLine={false} axisLine={false} />
                  <Tooltip
                    labelFormatter={(value) => formatDateTime(String(value)) ?? String(value)}
                    formatter={(value, name) => [`${Number(value).toFixed(1)}%`, name]}
                    contentStyle={{ color: '#e5ecf5', background: '#151f2c', border: '1px solid #3a4b61', borderRadius: 7, fontSize: 11 }}
                    labelStyle={{ color: '#a5b1c2', marginBottom: 4 }}
                  />
                  <Legend wrapperStyle={{ color: '#a5b1c2', fontSize: 11, paddingTop: 8 }} />
                  <Line type="monotone" dataKey="cpu_usage" name="CPU" stroke="#a78bfa" strokeWidth={2} dot={false} activeDot={{ r: 3 }} connectNulls />
                  <Line type="monotone" dataKey="memory_usage" name="Memory" stroke="#73b4ff" strokeWidth={2} dot={false} activeDot={{ r: 3 }} connectNulls />
                  <Line type="monotone" dataKey="disk_usage" name="Disk" stroke="#f6bd60" strokeWidth={2} dot={false} activeDot={{ r: 3 }} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="panel dashboard-panel dashboard-health-panel">
          <div className="dashboard-panel-heading">
            <div>
              <span className="dashboard-section-kicker">PROCESS HEALTH</span>
              <h2>Health overview</h2>
              <p>Health reported in the latest process snapshot.</p>
            </div>
          </div>
          {loadingDashboard ? (
            <div className="dashboard-state" role="status"><span className="dashboard-loader" />Loading process health…</div>
          ) : !overview ? (
            <div className="dashboard-state">No current health snapshot is available.</div>
          ) : (
            <div className="dashboard-health-stats">
              <div className="dashboard-health-stat healthy"><span>Healthy</span><strong>{healthyCount}</strong></div>
              <div className="dashboard-health-stat warning"><span>Warning</span><strong>{warningCount}</strong></div>
              <div className="dashboard-health-stat critical"><span>Critical</span><strong>{criticalCount}</strong></div>
              <div className="dashboard-health-stat total"><span>Total processes</span><strong>{overview.process_count}</strong></div>
            </div>
          )}
        </section>
      </div>

      <div className="dashboard-content-grid dashboard-detail-grid">
        <section className="panel dashboard-panel dashboard-process-panel">
          <div className="dashboard-panel-heading">
            <div>
              <span className="dashboard-section-kicker">LATEST SNAPSHOT</span>
              <h2>Process snapshot</h2>
              <p>Review process health and open controls for a process.</p>
            </div>
            <button className="text-button dashboard-view-all" type="button" onClick={onViewProcesses}>All processes</button>
          </div>
          {loadingDashboard ? (
            <div className="dashboard-state" role="status"><span className="dashboard-loader" />Loading process snapshot…</div>
          ) : !overview ? (
            <div className="dashboard-state">No process snapshot is available for this agent.</div>
          ) : overview.processes.length === 0 ? (
            <div className="dashboard-state">The latest snapshot contains no processes.</div>
          ) : (
            <div className="table-wrap dashboard-process-table-wrap">
              <table className="dashboard-process-table">
                <thead><tr><th>Process</th><th>PID</th><th>CPU</th><th>Memory</th><th>Status</th><th>Health</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {overview.processes.slice(0, 7).map((process) => {
                    const health = process.health_status || 'Unknown'
                    const healthLabel = health.toLowerCase() === 'unhealthy' ? 'Critical' : health.charAt(0).toUpperCase() + health.slice(1)
                    return (
                      <tr key={`${process.pid}-${process.name}`}>
                        <td><strong className="dashboard-process-name">{process.name}</strong></td>
                        <td>{process.pid}</td>
                        <td>{Number(process.cpu_percent).toFixed(1)}%</td>
                        <td>{formatBytes(process.memory_rss) ?? '—'}</td>
                        <td>{process.status || '—'}</td>
                        <td><HealthBadge status={healthLabel} /></td>
                        <td><button className="dashboard-row-action" type="button" onClick={() => onOpenProcess(process)}>Controls</button></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel dashboard-panel dashboard-activity-panel">
          <div className="dashboard-panel-heading">
            <div>
              <span className="dashboard-section-kicker">AGENT EVENTS</span>
              <h2>Recent activity</h2>
              <p>Latest recorded events for the selected agent.</p>
            </div>
            <button className="text-button dashboard-view-all" type="button" onClick={onViewActivity}>View all</button>
          </div>
          {loadingActivity ? (
            <div className="dashboard-state" role="status"><span className="dashboard-loader" />Loading recent activity…</div>
          ) : activityError ? (
            <div className="dashboard-state dashboard-state-error" role="alert">{activityError}</div>
          ) : agentActivities.length === 0 ? (
            <div className="dashboard-state">No recent activity is available for this agent.</div>
          ) : (
            <ol className="dashboard-activity-list">
              {agentActivities.slice(0, 5).map((activity) => (
                <li key={activity.id}>
                  <span className="dashboard-activity-marker" />
                  <div className="dashboard-activity-copy">
                    <div className="dashboard-activity-meta"><span>{activity.event_type}</span><time dateTime={activity.created_at}>{formatDateTime(activity.created_at) ?? activity.created_at}</time></div>
                    <p>{activity.message}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </div>
  )
}
