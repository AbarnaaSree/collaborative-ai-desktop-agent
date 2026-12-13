
import { useEffect, useRef, useState } from 'react'
import './App.css'
import Login from './Login'
import { apiRequest, apiPostRequest } from './api'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend as ChartLegend,
  ResponsiveContainer,
} from 'recharts'
interface Agent {
  id: number
  agent_uid: string
  name: string
  hostname: string
  os: string
  version: string
  status: string
  last_heartbeat: string | null
}

interface DashboardProcess {
  pid: number
  name: string
  status: string
  cpu_percent: number
  memory_rss: number
  create_time: number | null
  health_status: string
  health_reasons: string[]
}

interface DashboardOverview {
  agent: Agent
  metrics: {
    cpu_usage: number | null
    memory_usage: number | null
    disk_usage: number | null
    memory_total: number | null
    memory_available: number | null
    disk_total: number | null
    disk_free: number | null
    uptime_seconds: number | null
    recorded_at: string | null
  } | null
  processes: DashboardProcess[]
  process_count: number
}

interface ActivityLog {
  id: number
  agent_id: number
  event_type: string
  message: string
  created_at: string
}

interface ResourceMetric {
  id: number
  agent_id: number
  cpu_usage: number
  memory_usage: number
  memory_total: number
  memory_available: number
  disk_usage: number
  disk_total: number
  disk_free: number
  uptime_seconds: number
  recorded_at: string
}
interface WebsiteMonitorSession {
  id: number
  session_uid: string
  name: string
  agent_type: string
  task_config: {
    url?: string
    interval_seconds?: number
    [key: string]: unknown
  }
  result: {
    is_available?: boolean
    status_code?: number | null
    response_time_ms?: number | null
    error_message?: string | null
    checked_at?: string
    [key: string]: unknown
  } | null
  status: string
  created_at: string
  started_at: string | null
  last_activity_at: string | null
  completed_at: string | null
}

interface WebsiteMonitorCheck {
  id: number
  session_id: number
  url: string
  is_available: boolean
  status_code: number | null
  response_time_ms: number | null
  error_message: string | null
  checked_at: string
  created_at: string
}

interface WebsiteMonitorAnalytics {
  period_hours: number
  total_checks: number
  available_checks: number
  failed_checks: number
  availability_percentage: number | null
  average_response_time_ms: number | null
  minimum_response_time_ms: number | null
  maximum_response_time_ms: number | null
  estimated_downtime_seconds: number
}

interface WebsiteMonitorIncident {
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

interface WebsiteMonitorIncidentSummary {
  total_incidents: number
  open_incidents: number
  resolved_incidents: number
  total_failures: number
  latest_detected_at: string | null
  latest_resolved_at: string | null
}
interface ProcessMonitorSession {
  id: number
  session_uid: string
  name: string
  agent_type: string
  task_config: {
    interval_seconds?: number
    monitor_cpu?: boolean
    monitor_memory?: boolean
    monitor_health?: boolean
    track_new_processes?: boolean
    track_terminated_processes?: boolean
  }
  result: Record<string, unknown> | null
  agent_id: number | null
  status: string
  created_at: string
  started_at: string | null
  last_activity_at: string | null
  completed_at: string | null
}

interface ProcessMonitorEvent {
  id: number
  session_id: number
  event_type: string
  pid: number
  process_name: string
  process_create_time: number
  previous_data: Record<string, unknown> | null
  current_data: Record<string, unknown> | null
  recorded_at: string
}
function formatMemory(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(2)} KB`
  }

  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function getProcessEventChanges(event: ProcessMonitorEvent): string[] {
  const previous = event.previous_data
  const current = event.current_data

  if (event.event_type === 'process_started' && current) {
    return [
      `CPU: ${Number(current.cpu_percent ?? 0).toFixed(1)}%`,
      `Memory: ${formatMemory(Number(current.memory_rss ?? 0))}`,
      `Health: ${String(current.health_status ?? 'Unknown')}`,
    ]
  }

  if (event.event_type === 'process_terminated' && previous) {
    return [
      `Last CPU: ${Number(previous.cpu_percent ?? 0).toFixed(1)}%`,
      `Last Memory: ${formatMemory(Number(previous.memory_rss ?? 0))}`,
      `Last Health: ${String(previous.health_status ?? 'Unknown')}`,
    ]
  }

  if (!previous || !current) {
    return ['No change details available']
  }

  const changes: string[] = []

  if (previous.cpu_percent !== current.cpu_percent) {
    changes.push(
      `CPU: ${Number(previous.cpu_percent ?? 0).toFixed(1)}% → ${Number(current.cpu_percent ?? 0).toFixed(1)}%`,
    )
  }

  if (previous.memory_rss !== current.memory_rss) {
    changes.push(
      `Memory: ${formatMemory(Number(previous.memory_rss ?? 0))} → ${formatMemory(Number(current.memory_rss ?? 0))}`,
    )
  }

  if (previous.health_status !== current.health_status) {
    changes.push(
      `Health: ${String(previous.health_status ?? 'Unknown')} → ${String(current.health_status ?? 'Unknown')}`,
    )
  }

  if (previous.status !== current.status) {
    changes.push(
      `Status: ${String(previous.status ?? 'Unknown')} → ${String(current.status ?? 'Unknown')}`,
    )
  }

  return changes.length > 0 ? changes : ['Process details updated']
}
interface AgentCommandStatus {
  command_uid: string
  command_type: string
  target_pid: number
  target_create_time: number
  target_process_name: string
  status: 'pending' | 'claimed' | 'succeeded' | 'failed'
  result_message: string | null
  created_at: string
  claimed_at: string | null
  completed_at: string | null
}

function normalizeHealth(status: string): string {
  const normalized = status.toLowerCase()

  if (normalized === 'unhealthy') {
    return 'critical'
  }

  if (
    normalized === 'healthy' ||
    normalized === 'warning' ||
    normalized === 'critical'
  ) {
    return normalized
  }

  return 'unknown'
}

function formatBytesToGB(bytes: number): string {
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`
}
function formatDateTime(value: string | null): string {
  if (!value) return 'N/A'

  // Backend timestamps without timezone information are stored in UTC.
  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
  const utcValue = hasTimezone ? value : `${value}Z`

  const date = new Date(utcValue)

  if (Number.isNaN(date.getTime())) return 'Invalid date'

  return date.toLocaleString()
}

function formatTime(value: string): string {
  if (!value) return ''

  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
  const utcValue = hasTimezone ? value : `${value}Z`

  const date = new Date(utcValue)

  if (Number.isNaN(date.getTime())) return ''

  return date.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}
interface AIChatMessage {
  role: 'user' | 'assistant'
  content: string
}

function App() {
  const [activeNav, setActiveNav] = useState('Overview')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('All')
  const [selectedProcess, setSelectedProcess] =
    useState<DashboardProcess | null>(null)

  const [agents, setAgents] = useState<Agent[]>([])
  const [selectedAgentId, setSelectedAgentId] = useState<number | null>(null)
  const [dashboard, setDashboard] = useState<DashboardOverview | null>(null)
  const [metricsHistory, setMetricsHistory] = useState<ResourceMetric[]>([])
  const [loadingMetricsHistory, setLoadingMetricsHistory] = useState(false)
  const [metricsHistoryError, setMetricsHistoryError] = useState('')
  const [activities, setActivities] = useState<ActivityLog[]>([])
  const [loadingActivity, setLoadingActivity] = useState(false)
  const [activityError, setActivityError] = useState('')
  const [monitorSessions, setMonitorSessions] =
  useState<WebsiteMonitorSession[]>([])
  const [selectedMonitorUid, setSelectedMonitorUid] = useState('')
  const [monitorHistory, setMonitorHistory] =
    useState<WebsiteMonitorCheck[]>([])
  const [loadingMonitor, setLoadingMonitor] = useState(false)
  const [monitorError, setMonitorError] = useState('')
  const [monitorActionLoading, setMonitorActionLoading] = useState(false)
  const [monitorActionError, setMonitorActionError] = useState('')
  const [monitorFormOpen, setMonitorFormOpen] = useState(false)
  const [monitorName, setMonitorName] = useState('')
  const [monitorUrl, setMonitorUrl] = useState('')
  const [monitorInterval, setMonitorInterval] = useState('60')
  const [creatingMonitor, setCreatingMonitor] = useState(false)
  const [createMonitorError, setCreateMonitorError] = useState('')
  const [monitorRefreshKey, setMonitorRefreshKey] = useState(0)
  const [monitorAnalytics, setMonitorAnalytics] =
  useState<WebsiteMonitorAnalytics | null>(null)
  const [monitorAnalyticsPeriod, setMonitorAnalyticsPeriod] = useState('24')
  const [loadingMonitorAnalytics, setLoadingMonitorAnalytics] = useState(false)
  const [monitorAnalyticsError, setMonitorAnalyticsError] = useState('')
  const [monitorIncidents, setMonitorIncidents] =
    useState<WebsiteMonitorIncident[]>([])
  const [monitorIncidentSummary, setMonitorIncidentSummary] =
    useState<WebsiteMonitorIncidentSummary | null>(null)
  const [loadingMonitorIncidents, setLoadingMonitorIncidents] = useState(false)
  const [monitorIncidentError, setMonitorIncidentError] = useState('')
  const [monitorIncidentFilter, setMonitorIncidentFilter] = useState<
    'all' | 'open' | 'resolved'
  >('all')
  const [processMonitorRefreshKey, setProcessMonitorRefreshKey] = useState(0)
  const [processMonitorSessions, setProcessMonitorSessions] =
  useState<ProcessMonitorSession[]>([])
  const [selectedProcessMonitorUid, setSelectedProcessMonitorUid] = useState('')
  const [processMonitorEvents, setProcessMonitorEvents] =
    useState<ProcessMonitorEvent[]>([])
  const [processEventFilter, setProcessEventFilter] = useState<
    'all' | 'process_started' | 'process_terminated' | 'process_changed'
  >('all')
  const [processEventPage, setProcessEventPage] = useState(0)
  const PROCESS_EVENTS_PER_PAGE = 100
  const [hasMoreProcessEvents, setHasMoreProcessEvents] = useState(false)
  const [loadingProcessMonitor, setLoadingProcessMonitor] = useState(false)
  const [processMonitorError, setProcessMonitorError] = useState('')
  const [processMonitorActionLoading, setProcessMonitorActionLoading] = useState(false)
  const [processMonitorActionError, setProcessMonitorActionError] = useState('')
  const [processMonitorFormOpen, setProcessMonitorFormOpen] = useState(false)
  const [processMonitorName, setProcessMonitorName] = useState('')
  const [processMonitorInterval, setProcessMonitorInterval] = useState('10')
  const [creatingProcessMonitor, setCreatingProcessMonitor] = useState(false)
  const [createProcessMonitorError, setCreateProcessMonitorError] = useState('')
  const [monitorCpu, setMonitorCpu] = useState(true)
  const [monitorMemory, setMonitorMemory] = useState(true)
  const [monitorHealth, setMonitorHealth] = useState(true)
  const [trackNewProcesses, setTrackNewProcesses] = useState(true)
  const [trackTerminatedProcesses, setTrackTerminatedProcesses] = useState(true)
  const [loadingAgents, setLoadingAgents] = useState(false)
  const [loadingDashboard, setLoadingDashboard] = useState(false)
  const [dashboardError, setDashboardError] = useState('')

  const [refreshKey, setRefreshKey] = useState(0)
  const [aiMessages, setAiMessages] = useState<AIChatMessage[]>([])
  const [aiInput, setAiInput] = useState('')
  const [aiLoading, setAiLoading] = useState(false)
  const [aiError, setAiError] = useState('')
  const [aiFailedMessage, setAiFailedMessage] = useState('')
  const aiConversationEndRef = useRef<HTMLDivElement>(null)

  const [token, setToken] = useState(
    () => sessionStorage.getItem('access_token') || '',
  )

  useEffect(() => {
    aiConversationEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [aiMessages, aiLoading, aiError])

  function handleLogin(accessToken: string) {
    sessionStorage.setItem('access_token', accessToken)
    setToken(accessToken)
  }

  function handleLogout() {
    sessionStorage.removeItem('access_token')
    setToken('')
    setAgents([])
    setSelectedAgentId(null)
    setDashboard(null)
    setAiMessages([])
    setAiInput('')
    setAiFailedMessage('')
  }
  async function handleSendAIMessage(messageOverride?: string, isRetry = false) {
    const message = (messageOverride ?? aiInput).trim()

    if (!message || !token || aiLoading) return

    setAiInput('')
    setAiError('')
    setAiFailedMessage('')
    if (!isRetry) {
      setAiMessages((current) => [...current, { role: 'user', content: message }])
    }
    setAiLoading(true)

    try {
      const response = await apiPostRequest<{
        reply: string
        model: string
      }>('/ai/chat', token, { message })

      setAiMessages((current) => [
        ...current,
        { role: 'assistant', content: response.reply },
      ])
      setAiFailedMessage('')
    } catch (error) {
      const status = error instanceof Error
        ? (error as Error & { status?: number }).status
        : undefined
      if (status === 401) {
        handleLogout()
        setAiError('Your session has expired. Please sign in again to continue.')
        setAiInput('')
        setAiFailedMessage('')
      } else if (status === 403) {
        setAiError('You do not have permission to use the AI Assistant.')
        setAiFailedMessage(message)
      } else if (status === 502 || status === 503 || status === 504) {
        setAiError('The AI service is temporarily unavailable. Please try again shortly.')
      } else {
        setAiError(error instanceof Error ? error.message : 'Unable to get an AI response. Please try again.')
      }
      setAiFailedMessage(message)
      setAiInput(message)
    } finally {
      setAiLoading(false)
    }
  }

  async function handleCreateMonitor() {
    if (!token) return

    setCreateMonitorError('')

    const trimmedName = monitorName.trim()
    const trimmedUrl = monitorUrl.trim()
    const interval = Number(monitorInterval)

    if (!trimmedName) {
      setCreateMonitorError('Please enter a monitor name.')
      return
    }

    if (!/^https?:\/\/.+/i.test(trimmedUrl)) {
      setCreateMonitorError('Enter a valid URL starting with http:// or https://')
      return
    }

    if (!Number.isInteger(interval) || interval < 5 || interval > 3600) {
      setCreateMonitorError('Interval must be between 5 and 3600 seconds.')
      return
    }

    setCreatingMonitor(true)

    try {
      const createdSession = await apiPostRequest<WebsiteMonitorSession>(
        '/sessions',
        token,
        {
          name: trimmedName,
          agent_type: 'website_monitor',
          task_config: {
            url: trimmedUrl,
            interval_seconds: interval,
          },
        },
      )

      const startedSession = await apiPostRequest<WebsiteMonitorSession>(
        `/sessions/${createdSession.session_uid}/start`,
        token,
        {},
      )

      setMonitorSessions((current) => [
        startedSession,
        ...current.filter(
          (session) => session.session_uid !== startedSession.session_uid,
        ),
      ])
      setSelectedMonitorUid(startedSession.session_uid)
      setMonitorName('')
      setMonitorUrl('')
      setMonitorInterval('60')
      setMonitorFormOpen(false)
      setMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setCreateMonitorError(
        error instanceof Error ? error.message : 'Failed to create monitor.',
      )
    } finally {
      setCreatingMonitor(false)
    }
  }

  async function handleStopProcess() {
    if (
      !selectedProcess ||
      selectedAgentId === null ||
      selectedProcess.create_time === null
    ) {
      return
    }

    const confirmed = window.confirm(
      `Are you sure you want to stop "${selectedProcess.name}" (PID ${selectedProcess.pid})?`,
    )

    if (!confirmed) return

    try {
      const result = await apiPostRequest<{ command_uid: string }>(
        `/agents/${selectedAgentId}/commands/stop-process`,
        token,
        {
          pid: selectedProcess.pid,
          create_time: selectedProcess.create_time,
          process_name: selectedProcess.name,
        },
      )

      const commandUid = result.command_uid

      for (let attempt = 0; attempt < 30; attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 2000))

        const command = await apiRequest<AgentCommandStatus>(
          `/agents/commands/${commandUid}`,
          token,
        )

        if (command.status === 'succeeded') {
          window.alert(
            command.result_message || 'Process stopped successfully.',
          )
          setRefreshKey((current) => current + 1)
          return
        }

        if (command.status === 'failed') {
          window.alert(
            command.result_message || 'Failed to stop the process.',
          )
          setRefreshKey((current) => current + 1)
          return
        }
      }

      window.alert(
        'The stop command is still pending. The agent may be offline or still processing it. Refresh the process list later to check.',
      )

      setRefreshKey((current) => current + 1)
    } catch (error) {
      window.alert(
        error instanceof Error
          ? error.message
          : 'Failed to queue or check the stop request.',
      )
    }
  }

  async function handleMonitorAction(
    action: 'start' | 'pause' | 'resume' | 'stop',
  ) {
    if (!token || !selectedMonitorUid) return

    setMonitorActionError('')
    setMonitorActionLoading(true)

    try {
      const updatedSession = await apiPostRequest<WebsiteMonitorSession>(
        `/sessions/${selectedMonitorUid}/${action}`,
        token,
        {},
      )

      setMonitorSessions((current) =>
        current.map((session) =>
          session.session_uid === updatedSession.session_uid
            ? updatedSession
            : session,
        ),
      )

      setMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setMonitorActionError(
        error instanceof Error
          ? error.message
          : `Failed to ${action} monitor.`,
      )
    } finally {
      setMonitorActionLoading(false)
    }
  }

  async function handleCreateProcessMonitor() {
    if (!token) return

    setCreateProcessMonitorError('')

    const trimmedName = processMonitorName.trim()
    const interval = Number(processMonitorInterval)

    if (!trimmedName) {
      setCreateProcessMonitorError('Please enter a session name.')
      return
    }

    if (selectedAgentId === null) {
      setCreateProcessMonitorError('Please select a desktop agent.')
      return
    }

    if (!Number.isInteger(interval) || interval < 5 || interval > 3600) {
      setCreateProcessMonitorError(
        'Interval must be between 5 and 3600 seconds.',
      )
      return
    }

    setCreatingProcessMonitor(true)

    try {
      const createdSession = await apiPostRequest<ProcessMonitorSession>(
        '/sessions',
        token,
        {
          name: trimmedName,
          agent_type: 'process_monitor',
          agent_id: selectedAgentId,
          task_config: {
            interval_seconds: interval,
            monitor_cpu: monitorCpu,
            monitor_memory: monitorMemory,
            monitor_health: monitorHealth,
            track_new_processes: trackNewProcesses,
            track_terminated_processes: trackTerminatedProcesses,
          },
        },
      )

      const startedSession = await apiPostRequest<ProcessMonitorSession>(
        `/sessions/${createdSession.session_uid}/start`,
        token,
        {},
      )

      setProcessMonitorSessions((current) => [
        startedSession,
        ...current.filter(
          (session) => session.session_uid !== startedSession.session_uid,
        ),
      ])

      setSelectedProcessMonitorUid(startedSession.session_uid)
      setProcessMonitorName('')
      setProcessMonitorInterval('10')
      setProcessMonitorFormOpen(false)
      setProcessMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setCreateProcessMonitorError(
        error instanceof Error
          ? error.message
          : 'Failed to create process monitor.',
      )
    } finally {
      setCreatingProcessMonitor(false)
    }
  }
  async function handleProcessMonitorAction(
    action: 'start' | 'pause' | 'resume' | 'stop',
  ) {
    if (!token || !selectedProcessMonitorUid) return

    setProcessMonitorActionError('')
    setProcessMonitorActionLoading(true)

    try {
      const updatedSession = await apiPostRequest<ProcessMonitorSession>(
        `/sessions/${selectedProcessMonitorUid}/${action}`,
        token,
        {},
      )

      setProcessMonitorSessions((current) =>
        current.map((session) =>
          session.session_uid === updatedSession.session_uid
            ? updatedSession
            : session,
        ),
      )

      setProcessMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setProcessMonitorActionError(
        error instanceof Error
          ? error.message
          : `Failed to ${action} process monitor.`,
      )
    } finally {
      setProcessMonitorActionLoading(false)
    }
  }

  async function handleExportProcessMonitorCsv() {
    if (!token || !selectedProcessMonitorUid) return

    setProcessMonitorActionError('')
    setProcessMonitorActionLoading(true)

    try {
      const batchSize = 500
      let offset = 0
      let allEvents: ProcessMonitorEvent[] = []

      while (true) {
        const batch = await apiRequest<ProcessMonitorEvent[]>(
          `/sessions/${selectedProcessMonitorUid}/process-events?limit=${batchSize}&offset=${offset}`,
          token,
        )

        allEvents = [...allEvents, ...batch]
        offset += batch.length

        if (batch.length < batchSize) break
      }

      const filteredEvents = allEvents.filter((event) =>
        processEventFilter === 'all'
          ? true
          : event.event_type === processEventFilter,
      )

      if (filteredEvents.length === 0) {
        setProcessMonitorActionError('No events available to export.')
        return
      }

      const headers = [
        'Event ID',
        'Event Type',
        'Process Name',
        'PID',
        'Process Creation Time',
        'Recorded At',
        'Previous Data',
        'Current Data',
      ]

      const escapeCsvValue = (value: unknown) => {
        let text =
          value === null || value === undefined
            ? ''
            : typeof value === 'object'
              ? JSON.stringify(value)
              : String(value)

        if (/^[=+\-@]/.test(text)) {
          text = `'${text}`
        }

        return `"${text.replace(/"/g, '""')}"`
      }

      const rows = filteredEvents.map((event) => [
        event.id,
        event.event_type,
        event.process_name,
        event.pid,
        event.process_create_time,
        event.recorded_at,
        event.previous_data,
        event.current_data,
      ])

      const csvContent = [headers, ...rows]
        .map((row) => row.map(escapeCsvValue).join(','))
        .join('\r\n')

      const blob = new Blob(['\uFEFF', csvContent], {
        type: 'text/csv;charset=utf-8;',
      })

      const downloadUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')

      link.href = downloadUrl
      link.download = `process-monitor-${selectedProcessMonitorUid.slice(0, 8)}-${processEventFilter}.csv`

      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(downloadUrl)
    } catch (error) {
      setProcessMonitorActionError(
        error instanceof Error
          ? error.message
          : 'Failed to export process-monitor events.',
      )
    } finally {
      setProcessMonitorActionLoading(false)
    }
  }

  // Load agents belonging to the logged-in user.
  useEffect(() => {
    if (!token) {
      setAgents([])
      setSelectedAgentId(null)
      return
    }

    let cancelled = false

    async function loadAgents() {
      setLoadingAgents(true)

      try {
        const result = await apiRequest<Agent[]>('/dashboard/agents', token)

        if (!cancelled) {
          setAgents(result)
        }
      } catch (error) {
        if (!cancelled) {
          console.error('Failed to load agents:', error)
          setAgents([])
          setDashboardError(
            error instanceof Error ? error.message : 'Failed to load agents',
          )
        }
      } finally {
        if (!cancelled) {
          setLoadingAgents(false)
        }
      }
    }

    loadAgents()

    return () => {
      cancelled = true
    }
  }, [token])

  // Select the first agent automatically when agents are loaded.
  useEffect(() => {
    if (agents.length === 0) {
      setSelectedAgentId(null)
      return
    }

    setSelectedAgentId((current) => {
      const currentAgentExists = agents.some((agent) => agent.id === current)

      return currentAgentExists ? current : agents[0].id
    })
  }, [agents])

  // Load the selected agent's metrics and latest process snapshot.
  useEffect(() => {
    if (!token || selectedAgentId === null) {
      setDashboard(null)
      return
    }

    let cancelled = false

    async function loadDashboard() {
      setLoadingDashboard(true)
      setDashboardError('')
      setDashboard(null)

      try {
        const result = await apiRequest<DashboardOverview>(
          `/dashboard/overview/${selectedAgentId}`,
          token,
        )

        if (!cancelled) {
          setDashboard(result)
        }
      } catch (error) {
        if (!cancelled) {
          console.error('Failed to load dashboard overview:', error)
          setDashboardError(
            error instanceof Error
              ? error.message
              : 'Failed to load dashboard overview',
          )
        }
      } finally {
        if (!cancelled) {
          setLoadingDashboard(false)
        }
      }
    }

    loadDashboard()

    return () => {
      cancelled = true
    }
  }, [token, selectedAgentId, refreshKey])

  // Load resource metrics history for the selected agent.
  useEffect(() => {
    if (!token || selectedAgentId === null) {
      setMetricsHistory([])
      return
    }

    let cancelled = false

    async function loadMetricsHistory() {
      setLoadingMetricsHistory(true)
      setMetricsHistoryError('')

      try {
        const result = await apiRequest<ResourceMetric[]>(
          `/dashboard/metrics-history/${selectedAgentId}?limit=100`,
          token,
        )

        if (!cancelled) {
          // API returns newest first; chart should display oldest first.
          setMetricsHistory([...result].reverse())
        }
      } catch (error) {
        if (!cancelled) {
          setMetricsHistoryError(
            error instanceof Error
              ? error.message
              : 'Failed to load metrics history',
          )
          setMetricsHistory([])
        }
      } finally {
        if (!cancelled) {
          setLoadingMetricsHistory(false)
        }
      }
    }

    loadMetricsHistory()

    return () => {
      cancelled = true
    }
  }, [token, selectedAgentId, refreshKey])


  // Load recent activity for the selected agent.
  useEffect(() => {
    if (!token || selectedAgentId === null) {
      setActivities([])
      return
    }

    let cancelled = false

    async function loadActivity() {
      setLoadingActivity(true)
      setActivityError('')

      try {
        const result = await apiRequest<ActivityLog[]>(
          `/dashboard/activity/${selectedAgentId}?limit=${activeNav === 'Activity Logs' ? 100 : 10}`,
          token,
        )

        if (!cancelled) {
          setActivities(result)
        }
      } catch (error) {
        if (!cancelled) {
          console.error('Failed to load activity:', error)
          setActivityError(
            error instanceof Error
              ? error.message
              : 'Failed to load activity',
          )
          setActivities([])
        }
      } finally {
        if (!cancelled) {
          setLoadingActivity(false)
        }
      }
    }

    loadActivity()

    return () => {
      cancelled = true
    }
  }, [token, selectedAgentId, refreshKey, activeNav])

  // Load website-monitor sessions belonging to the logged-in user.
  useEffect(() => {
    if (!token) {
      setMonitorSessions([])
      setSelectedMonitorUid('')
      setMonitorHistory([])
      return
    }

    let cancelled = false

    async function loadMonitorSessions() {
      setLoadingMonitor(true)
      setMonitorError('')

      try {
        const result = await apiRequest<WebsiteMonitorSession[]>(
          '/sessions',
          token,
        )

        if (!cancelled) {
          const websiteSessions = result.filter(
            (session) => session.agent_type === 'website_monitor',
          )

          setMonitorSessions(websiteSessions)

          setSelectedMonitorUid((current) => {
            const currentExists = websiteSessions.some(
              (session) => session.session_uid === current,
            )

            return currentExists
              ? current
              : websiteSessions[0]?.session_uid ?? ''
          })
        }
      } catch (error) {
        if (!cancelled) {
          setMonitorError(
            error instanceof Error
              ? error.message
              : 'Failed to load website-monitor sessions',
          )
          setMonitorSessions([])
        }
      } finally {
        if (!cancelled) {
          setLoadingMonitor(false)
        }
      }
    }

    loadMonitorSessions()

    return () => {
      cancelled = true
    }
  }, [token])
  // Load events for the selected process-monitor session.
  useEffect(() => {
    if (!token || !selectedProcessMonitorUid) {
      setProcessMonitorEvents([])
      return
    }

    let cancelled = false

    async function loadProcessMonitorEvents() {
      setLoadingProcessMonitor(true)
      setProcessMonitorError('')

      try {
        const result = await apiRequest<ProcessMonitorEvent[]>(
          `/sessions/${selectedProcessMonitorUid}/process-events?limit=${PROCESS_EVENTS_PER_PAGE}&offset=${processEventPage * PROCESS_EVENTS_PER_PAGE}`,
          token,
        )

        if (!cancelled) {
          setProcessMonitorEvents(result)
          setHasMoreProcessEvents(result.length === PROCESS_EVENTS_PER_PAGE)
        }
      } catch (error) {
        if (!cancelled) {
          setProcessMonitorError(
            error instanceof Error
              ? error.message
              : 'Failed to load process-monitor events',
          )
          setProcessMonitorEvents([])
          setHasMoreProcessEvents(false)
        }
      } finally {
        if (!cancelled) {
          setLoadingProcessMonitor(false)
        }
      }
    }

    loadProcessMonitorEvents()

    return () => {
      cancelled = true
    }
  }, [token, selectedProcessMonitorUid, processMonitorRefreshKey, processEventPage])
  // Load process-monitor sessions belonging to the logged-in user.
  useEffect(() => {
    if (!token) {
      setProcessMonitorSessions([])
      setSelectedProcessMonitorUid('')
      setProcessMonitorEvents([])
      return
    }

    let cancelled = false

    async function loadProcessMonitorSessions() {
      setLoadingProcessMonitor(true)
      setProcessMonitorError('')

      try {
        const result = await apiRequest<ProcessMonitorSession[]>(
          '/sessions',
          token,
        )

        if (!cancelled) {
          const sessions = result.filter(
            (session) => session.agent_type === 'process_monitor',
          )

          setProcessMonitorSessions(sessions)

          setSelectedProcessMonitorUid((current) => {
            const exists = sessions.some(
              (session) => session.session_uid === current,
            )

            return exists ? current : sessions[0]?.session_uid ?? ''
          })
        }
      } catch (error) {
        if (!cancelled) {
          setProcessMonitorError(
            error instanceof Error
              ? error.message
              : 'Failed to load process-monitor sessions',
          )
          setProcessMonitorSessions([])
        }
      } finally {
        if (!cancelled) {
          setLoadingProcessMonitor(false)
        }
      }
    }

    loadProcessMonitorSessions()

    return () => {
      cancelled = true
    }
  }, [token, processMonitorRefreshKey])

  // Load history for the selected website-monitor session.
  useEffect(() => {
    if (!token || !selectedMonitorUid) {
      setMonitorHistory([])
      return
    }

    let cancelled = false

    async function loadMonitorHistory() {
      setLoadingMonitor(true)
      setMonitorError('')

      try {
        const result = await apiRequest<WebsiteMonitorCheck[]>(
          `/sessions/${selectedMonitorUid}/history`,
          token,
        )

        if (!cancelled) {
          setMonitorHistory(result)
        }
      } catch (error) {
        if (!cancelled) {
          setMonitorError(
            error instanceof Error
              ? error.message
              : 'Failed to load website-monitor history',
          )
          setMonitorHistory([])
        }
      } finally {
        if (!cancelled) {
          setLoadingMonitor(false)
        }
      }
    }

    loadMonitorHistory()

    return () => {
      cancelled = true
    }
  }, [token, selectedMonitorUid, monitorRefreshKey])
  // Load analytics for the selected website-monitor session.
  useEffect(() => {
    if (!token || !selectedMonitorUid) {
      setMonitorAnalytics(null)
      return
    }

    let cancelled = false

    async function loadMonitorAnalytics() {
      setLoadingMonitorAnalytics(true)
      setMonitorAnalyticsError('')

      try {
        const result = await apiRequest<WebsiteMonitorAnalytics>(
          `/sessions/${selectedMonitorUid}/analytics?period_hours=${monitorAnalyticsPeriod}`,
          token,
        )

        if (!cancelled) {
          setMonitorAnalytics(result)
        }
      } catch (error) {
        if (!cancelled) {
          setMonitorAnalyticsError(
            error instanceof Error
              ? error.message
              : 'Failed to load website-monitor analytics',
          )
          setMonitorAnalytics(null)
        }
      } finally {
        if (!cancelled) {
          setLoadingMonitorAnalytics(false)
        }
      }
    }

    loadMonitorAnalytics()

    return () => {
      cancelled = true
    }
  }, [
    token,
    selectedMonitorUid,
    monitorAnalyticsPeriod,
    monitorRefreshKey,
  ])
  // Load incidents and incident summary for the selected website-monitor session.
  useEffect(() => {
    if (!token || !selectedMonitorUid) {
      setMonitorIncidents([])
      setMonitorIncidentSummary(null)
      return
    }

    let cancelled = false

    async function loadMonitorIncidents() {
      setLoadingMonitorIncidents(true)
      setMonitorIncidentError('')

      try {
        const [incidents, summary] = await Promise.all([
          apiRequest<WebsiteMonitorIncident[]>(
            `/sessions/${selectedMonitorUid}/incidents?limit=500&offset=0`,
            token,
          ),
          apiRequest<WebsiteMonitorIncidentSummary>(
            `/sessions/${selectedMonitorUid}/incident-summary`,
            token,
          ),
        ])

        if (!cancelled) {
          setMonitorIncidents(incidents)
          setMonitorIncidentSummary(summary)
        }
      } catch (error) {
        if (!cancelled) {
          setMonitorIncidentError(
            error instanceof Error
              ? error.message
              : 'Failed to load website-monitor incidents',
          )
          setMonitorIncidents([])
          setMonitorIncidentSummary(null)
        }
      } finally {
        if (!cancelled) {
          setLoadingMonitorIncidents(false)
        }
      }
    }

    loadMonitorIncidents()

    return () => {
      cancelled = true
    }
  }, [token, selectedMonitorUid, monitorRefreshKey])
  const filteredMonitorIncidents = monitorIncidents.filter((incident) => {
    if (monitorIncidentFilter === 'all') return true
    return incident.status === monitorIncidentFilter
  })
  const processes = dashboard?.processes ?? []

  const filteredProcesses = processes.filter((process) => {
    const matchesSearch = process.name
      .toLowerCase()
      .includes(search.toLowerCase())

    const health = normalizeHealth(process.health_status)
    const matchesFilter = filter === 'All' || health === filter.toLowerCase()

    return matchesSearch && matchesFilter
  })

  const healthyCount = processes.filter(
    (process) => normalizeHealth(process.health_status) === 'healthy',
  ).length

  const warningCount = processes.filter(
    (process) => normalizeHealth(process.health_status) === 'warning',
  ).length

  const criticalCount = processes.filter(
    (process) => normalizeHealth(process.health_status) === 'critical',
  ).length

  const alertCount = warningCount + criticalCount
  const averageCpu =
    metricsHistory.length > 0
      ? metricsHistory.reduce((total, item) => total + item.cpu_usage, 0) /
        metricsHistory.length
      : null

  const averageMemory =
    metricsHistory.length > 0
      ? metricsHistory.reduce((total, item) => total + item.memory_usage, 0) /
        metricsHistory.length
      : null

  const averageDisk =
    metricsHistory.length > 0
      ? metricsHistory.reduce((total, item) => total + item.disk_usage, 0) /
        metricsHistory.length
      : null

  const totalMonitorChecks = monitorHistory.length

  const availableMonitorChecks = monitorHistory.filter(
    (check) => check.is_available,
  ).length

  const unavailableMonitorChecks =
    totalMonitorChecks - availableMonitorChecks

  const monitorAvailability =
    totalMonitorChecks > 0
      ? (availableMonitorChecks / totalMonitorChecks) * 100
      : null

  const responseTimeChecks = monitorHistory.filter(
    (check) => check.response_time_ms !== null,
  )

  const averageMonitorResponseTime =
    responseTimeChecks.length > 0
      ? responseTimeChecks.reduce(
          (total, check) => total + check.response_time_ms!,
          0,
        ) / responseTimeChecks.length
      : null
  const selectedMonitorSession = monitorSessions.find(
    (session) => session.session_uid === selectedMonitorUid,
  )
  const handleExportMonitorCsv = () => {
    if (!selectedMonitorUid || monitorHistory.length === 0) {
      return
    }

    const headers = [
      'Website URL',
      'Available',
      'HTTP Status',
      'Response Time (ms)',
      'Checked At',
    ]

    const rows = monitorHistory.map((check) => [
      check.url,
      check.is_available ? 'Available' : 'Unavailable',
      check.status_code ?? '',
      check.response_time_ms ?? '',
      check.checked_at,
    ])

    const escapeCsvValue = (value: string | number | boolean) => {
      let text = String(value)

      if (/^[=+\-@]/.test(text)) {
        text = `'${text}`
      }

      return `"${text.replace(/"/g, '""')}"`
    }

    const csvContent = [headers, ...rows]
      .map((row) => row.map(escapeCsvValue).join(','))
      .join('\r\n')

    const blob = new Blob(['\uFEFF', csvContent], {
      type: 'text/csv;charset=utf-8;',
    })

    const downloadUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')

    link.href = downloadUrl
    link.download = `website-monitor-${selectedMonitorUid.slice(0, 8)}.csv`

    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(downloadUrl)
  }
  const selectedAgent = agents.find(
    (agent) => agent.id === selectedAgentId,
  )

  if (!token) {
    return <Login onLogin={handleLogin} />
  }

  return (
    <div className="dashboard">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">✦</div>
          <div>
            <strong>Orbit</strong>
            <span>Desktop Agent</span>
          </div>
        </div>

        <div className="workspace-label">WORKSPACE</div>

        <nav className="navigation">
          {[
            ['Overview', '◫'],
            ['Processes', '▤'],
            ['Health Monitor', '♡'],
            ['Activity Logs', '◷'],
            ['Website Monitor', '◎'],
            ['Process Monitor', '▤'],
            ['Reports', '▥'],
            ['AI Assistant', '✦'],
          ].map(([label, icon]) => (
            <button
              key={label}
              className={`nav-item ${activeNav === label ? 'active' : ''}`}
              onClick={() => setActiveNav(label)}
            >
              <span className="nav-icon">{icon}</span>
              {label}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="agent-mini">
            <span className="online-dot" />
            <div>
              <strong>{selectedAgent?.name ?? 'Desktop Agent'}</strong>
              <small>
                {selectedAgent?.status ?? 'No agent selected'}
              </small>
            </div>
          </div>

          <button className="nav-item" onClick={handleLogout}>
            <span className="nav-icon">↪</span>
            Sign out
          </button>

          <div className="profile">
            <div className="avatar">A</div>
            <div>
              <strong>Workspace</strong>
              <small>Authenticated user</small>
            </div>
            <span className="profile-menu">•••</span>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{activeNav}</strong>
          </div>

          <div className="topbar-actions">
            <span className="demo-label">
              {dashboard?.metrics ? 'AGENT DATA' : 'NO METRICS'}
            </span>
            <button className="icon-button" aria-label="Notifications">
              ♧
            </button>
            <div className="avatar small">A</div>
          </div>
        </header>

        <div className="page-content">
          <section className="page-heading">
            <div>
              <p className="eyebrow">MONITORING CENTER</p>
              <h1>{activeNav}</h1>
              <p className="subtitle">
                {activeNav === 'AI Assistant'
                  ? 'Ask questions and get assistance powered by AI.'
                  : activeNav === 'Website Monitor'
                    ? 'View website monitoring sessions and their check history.'
                    : activeNav === 'Process Monitor'
                      ? 'Track process activity, resource changes, and process events from your desktop agent.'
                      : activeNav === 'Activity Logs'
                    ? 'Review event history from your connected desktop agent.'
                    : activeNav === 'Processes'
                      ? 'View and manage processes running on your desktop agent.'
                      : activeNav === 'Reports'
                        ? 'Review system activity and monitoring reports.'
                        : activeNav === 'Health Monitor'
                          ? 'Monitor system health and resource usage.'
                          : 'Monitor your desktop environment and application health.'}
              </p>
            </div>

            <div className="page-heading-actions">
              {activeNav !== 'AI Assistant' && (
                <>
                  {agents.length > 0 && (
                <select
                  aria-label="Select desktop agent"
                  value={selectedAgentId ?? ''}
                  onChange={(event) =>
                    setSelectedAgentId(
                      event.target.value ? Number(event.target.value) : null,
                    )
                  }
                >
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name} — {agent.hostname}
                    </option>
                  ))}
                </select>
              )}

              <button
                className="primary-button"
                onClick={() => {
                  if (activeNav === 'Website Monitor') {
                    setMonitorRefreshKey((current) => current + 1)
                  } else if (activeNav === 'Process Monitor') {
                    setProcessMonitorRefreshKey((current) => current + 1)
                  } else {
                    setRefreshKey((current) => current + 1)
                  }
                }}
                disabled={loadingDashboard}
              >
                ↻ {loadingDashboard
                  ? 'Refreshing...'
                  : activeNav === 'Website Monitor'
                    ? 'Refresh history'
                    : activeNav === 'Process Monitor'
                      ? 'Refresh events'
                    : activeNav === 'Activity Logs'
                      ? 'Refresh activity'
                      : activeNav === 'Processes'
                        ? 'Refresh processes'
                        : activeNav === 'Health Monitor'
                          ? 'Refresh health'
                          : activeNav === 'Reports'
                            ? 'Refresh reports'
                            : 'Refresh overview'}
              </button>
              </>
            )}
            </div>
          </section>

          {activeNav === 'Website Monitor' && (
            <section className="panel">
              <div className="website-monitor-toolbar">
                <div className="website-monitor-toolbar-top">
                  <div>
                    <p className="eyebrow">WEBSITE MONITOR</p>
                    <h2>Monitoring history</h2>
                    <p className="subtitle">
                      Manage your monitoring sessions and review website availability.
                    </p>
                  </div>

                  <button
                    className="primary-button"
                    type="button"
                    onClick={() => {
                      setMonitorFormOpen((current) => !current)
                      setCreateMonitorError('')
                    }}
                  >
                    + Create Monitor
                  </button>
                </div>

                {monitorActionError && (
                  <div className="login-error">{monitorActionError}</div>
                )}

                <div className="website-monitor-controls">
                  <select
                    aria-label="Select website monitoring session"
                    value={selectedMonitorUid}
                    onChange={(event) => setSelectedMonitorUid(event.target.value)}
                  >
                    <option value="">Select a monitoring session</option>
                    {monitorSessions.map((session) => (
                      <option key={session.session_uid} value={session.session_uid}>
                        {session.name} — {session.status}
                      </option>
                    ))}
                  </select>

                  <div className="website-monitor-actions">
                    <button
                      className="primary-button"
                      type="button"
                      onClick={() => handleMonitorAction('start')}
                      disabled={
                        !selectedMonitorUid ||
                        monitorActionLoading ||
                        monitorSessions.find(
                          (session) => session.session_uid === selectedMonitorUid,
                        )?.status === 'running'
                      }
                    >
                      {monitorActionLoading
                        ? 'Please wait...'
                        : monitorSessions.find(
                            (session) => session.session_uid === selectedMonitorUid,
                          )?.status === 'failed'
                          ? 'Restart Monitor'
                          : 'Start'}
                    </button>

                    <button
                      className="text-button"
                      type="button"
                      onClick={() => handleMonitorAction('pause')}
                      disabled={
                        !selectedMonitorUid ||
                        monitorActionLoading ||
                        monitorSessions.find(
                          (session) => session.session_uid === selectedMonitorUid,
                        )?.status !== 'running'
                      }
                    >
                      Pause
                    </button>

                    <button
                      className="text-button"
                      type="button"
                      onClick={() => handleMonitorAction('resume')}
                      disabled={
                        !selectedMonitorUid ||
                        monitorActionLoading ||
                        monitorSessions.find(
                          (session) => session.session_uid === selectedMonitorUid,
                        )?.status !== 'paused'
                      }
                    >
                      Resume
                    </button>

                    <button
                      className="text-button"
                      type="button"
                      onClick={() => handleMonitorAction('stop')}
                      disabled={
                        !selectedMonitorUid ||
                        monitorActionLoading ||
                        monitorSessions.find(
                          (session) => session.session_uid === selectedMonitorUid,
                        )?.status !== 'running'
                      }
                    >
                      Stop
                    </button>

                    <button
                      className="text-button"
                      type="button"
                      onClick={handleExportMonitorCsv}
                      disabled={!selectedMonitorUid || monitorHistory.length === 0}
                    >
                      Export CSV
                    </button>
                  </div>
                </div>
              </div>
              {monitorFormOpen && (
                <form
                  className="monitor-create-form"
                  onSubmit={(event) => {
                    event.preventDefault()
                    handleCreateMonitor()
                  }}
                >
                  <h3>Create Website Monitor</h3>

                  <label>
                    Monitor name
                    <input
                      type="text"
                      value={monitorName}
                      onChange={(event) => setMonitorName(event.target.value)}
                      placeholder="My Website Monitor"
                      maxLength={150}
                      required
                    />
                  </label>

                  <label>
                    Website URL
                    <input
                      type="url"
                      value={monitorUrl}
                      onChange={(event) => setMonitorUrl(event.target.value)}
                      placeholder="https://example.com"
                      required
                    />
                  </label>

                  <label>
                    Check interval (seconds)
                    <input
                      type="number"
                      value={monitorInterval}
                      onChange={(event) => setMonitorInterval(event.target.value)}
                      min={5}
                      max={3600}
                      step={1}
                      required
                    />
                  </label>

                  {createMonitorError && (
                    <div className="login-error">{createMonitorError}</div>
                  )}

                  <div className="page-heading-actions">
                    <button
                      className="primary-button"
                      type="submit"
                      disabled={creatingMonitor}
                    >
                      {creatingMonitor ? 'Creating...' : 'Create Monitor'}
                    </button>

                    <button
                      className="text-button"
                      type="button"
                      onClick={() => setMonitorFormOpen(false)}
                      disabled={creatingMonitor}
                    >
                      Cancel
                    </button>
                  </div>
                  </form>
              )}
              {loadingMonitor && (
                <p className="subtitle">Loading monitoring history...</p>
              )}

              {monitorError && (
                <div className="login-error">{monitorError}</div>
              )}

              {!loadingMonitor &&
                !monitorError &&
                monitorSessions.length === 0 && (
                  <p className="subtitle">
                    No website monitoring sessions found.
                  </p>
                )}

              {!loadingMonitor &&
                !monitorError &&
                selectedMonitorUid &&
                monitorHistory.length === 0 && (
                  <p className="subtitle">
                    No website checks have been recorded for this session yet.
                  </p>
                )}
              {selectedMonitorSession && (
                <div className="panel website-incidents-panel">
                  <div className="panel-header">
                    <div>
                      <p className="eyebrow">WEBSITE MONITOR DETAILS</p>
                      <h2>{selectedMonitorSession.name}</h2>
                    </div>
                    <span className={`status-badge ${selectedMonitorSession.status}`}>
                      {selectedMonitorSession.status}
                    </span>
                  </div>

                  <div className="metric-grid">
                    <MetricCard
                      title="Website"
                      value={selectedMonitorSession.task_config?.url ?? '—'}
                      change="Target URL"
                      icon="◎"
                      color="blue"
                    />

                    <MetricCard
                      title="Check Interval"
                      value={
                        selectedMonitorSession.task_config?.interval_seconds != null
                          ? `${selectedMonitorSession.task_config.interval_seconds} sec`
                          : '—'
                      }
                      change="Between checks"
                      icon="◷"
                      color="purple"
                    />

                    <MetricCard
                      title="Session Started"
                      value={
                        selectedMonitorSession.started_at
                          ? formatDateTime(selectedMonitorSession.started_at)
                          : 'Not started'
                      }
                      change="Start time"
                      icon="▶"
                      color="green"
                    />

                    <MetricCard
                      title="Last Activity"
                      value={
                        selectedMonitorSession.last_activity_at
                          ? formatDateTime(selectedMonitorSession.last_activity_at)
                          : 'No activity yet'
                      }
                      change="Latest session activity"
                      icon="↻"
                      color="orange"
                    />
                  </div>

                  {selectedMonitorSession.result?.error_message && (
                    <div className="login-error">
                      {selectedMonitorSession.result.error_message}
                    </div>
                  )}

                  <div className="monitor-session-meta">
                    <p>
                      <strong>Created:</strong>{' '}
                      {formatDateTime(selectedMonitorSession.created_at)}
                    </p>

                    <p>
                      <strong>Completed:</strong>{' '}
                      {formatDateTime(selectedMonitorSession.completed_at)}
                    </p>

                    <p>
                      <strong>Latest result:</strong>{' '}
                      {selectedMonitorSession.result?.is_available === true
                        ? 'Website available'
                        : selectedMonitorSession.result?.is_available === false
                          ? 'Website unavailable'
                          : 'No result yet'}
                    </p>

                    <p>
                      <strong>Latest HTTP status:</strong>{' '}
                      {selectedMonitorSession.result?.status_code ?? '—'}
                    </p>

                    <p>
                      <strong>Latest response time:</strong>{' '}
                      {selectedMonitorSession.result?.response_time_ms != null
                        ? `${selectedMonitorSession.result.response_time_ms} ms`
                        : '—'}
                    </p>
                  </div>
                </div>
              )}
              {selectedMonitorUid && (
                <div className="panel website-analytics-panel">
                  <div className="panel-header">
                    <div>
                      <p className="eyebrow">PERFORMANCE ANALYTICS</p>
                      <h2>Website Reliability</h2>
                      <p className="subtitle">
                        Availability and response-time statistics for the selected period.
                      </p>
                    </div>

                    <select
                      aria-label="Analytics time period"
                      value={monitorAnalyticsPeriod}
                      onChange={(event) =>
                        setMonitorAnalyticsPeriod(event.target.value)
                      }
                    >
                      <option value="1">Last hour</option>
                      <option value="24">Last 24 hours</option>
                      <option value="168">Last 7 days</option>
                      <option value="720">Last 30 days</option>
                    </select>
                  </div>

                  {loadingMonitorAnalytics && (
                    <p className="subtitle">Loading analytics...</p>
                  )}

                  {monitorAnalyticsError && (
                    <div className="login-error">
                      {monitorAnalyticsError}
                    </div>
                  )}

                  {!loadingMonitorAnalytics && monitorAnalytics && (
                    <>
                      <div className="metric-grid">
                        <MetricCard
                          title="Availability"
                          value={
                            monitorAnalytics.availability_percentage !== null
                              ? `${monitorAnalytics.availability_percentage.toFixed(2)}%`
                              : '—'
                          }
                          change={`${monitorAnalytics.available_checks} successful checks`}
                          icon="✓"
                          color="green"
                        />

                        <MetricCard
                          title="Total Checks"
                          value={String(monitorAnalytics.total_checks)}
                          change={`${monitorAnalytics.failed_checks} failed checks`}
                          icon="◉"
                          color="purple"
                        />

                        <MetricCard
                          title="Avg Response"
                          value={
                            monitorAnalytics.average_response_time_ms !== null
                              ? `${monitorAnalytics.average_response_time_ms.toFixed(0)} ms`
                              : '—'
                          }
                          change="Successful checks only"
                          icon="↗"
                          color="blue"
                        />

                        <MetricCard
                          title="Estimated Downtime"
                          value={`${(monitorAnalytics.estimated_downtime_seconds / 60).toFixed(1)} min`}
                          change="Failed checks × monitoring interval"
                          icon="△"
                          color="orange"
                        />
                      </div>
                      <div className="metric-grid">
                        <MetricCard
                          title="Minimum Response"
                          value={
                            monitorAnalytics.minimum_response_time_ms !== null
                              ? `${monitorAnalytics.minimum_response_time_ms.toFixed(0)} ms`
                              : '—'
                          }
                          change="Fastest successful check"
                          icon="↓"
                          color="green"
                        />

                        <MetricCard
                          title="Maximum Response"
                          value={
                            monitorAnalytics.maximum_response_time_ms !== null
                              ? `${monitorAnalytics.maximum_response_time_ms.toFixed(0)} ms`
                              : '—'
                          }
                          change="Slowest successful check"
                          icon="↑"
                          color="orange"
                        />
                      </div>

                      <p className="subtitle">
                        Downtime is an estimate based on failed checks and the
                        configured monitoring interval, not an exact outage duration.
                      </p>
                    </>
                  )}
                </div>
              )}
              {selectedMonitorUid && (
                <div className="panel monitor-session-details">
                  <div className="panel-header">
                    <div>
                      <p className="eyebrow">INCIDENT MANAGEMENT</p>
                      <h2>Website Incidents</h2>
                      <p className="subtitle">
                        Track detected outages, repeated failures, and recovery events.
                      </p>
                    </div>
                  </div>

                  {loadingMonitorIncidents && (
                    <p className="subtitle">Loading incident information...</p>
                  )}

                  {monitorIncidentError && (
                    <div className="login-error">
                      {monitorIncidentError}
                    </div>
                  )}

                  {!loadingMonitorIncidents && monitorIncidentSummary && (
                    <>
                      <div className="metric-grid">
                        <MetricCard
                          title="Total Incidents"
                          value={String(monitorIncidentSummary.total_incidents)}
                          change="Recorded outage incidents"
                          icon="⚠"
                          color="purple"
                        />

                        <MetricCard
                          title="Open Incidents"
                          value={String(monitorIncidentSummary.open_incidents)}
                          change="Awaiting recovery"
                          icon="!"
                          color="orange"
                        />

                        <MetricCard
                          title="Resolved Incidents"
                          value={String(monitorIncidentSummary.resolved_incidents)}
                          change="Recovery detected"
                          icon="✓"
                          color="green"
                        />

                        <MetricCard
                          title="Total Failures"
                          value={String(monitorIncidentSummary.total_failures)}
                          change="Across all incidents"
                          icon="△"
                          color="blue"
                        />
                      </div>

                      <div className="monitor-session-meta">
                        <p>
                          <strong>Latest incident detected:</strong>{' '}
                          {monitorIncidentSummary.latest_detected_at
                            ? formatDateTime(monitorIncidentSummary.latest_detected_at)
                            : 'No incidents'}
                        </p>

                        <p>
                          <strong>Latest recovery detected:</strong>{' '}
                          {monitorIncidentSummary.latest_resolved_at
                            ? formatDateTime(monitorIncidentSummary.latest_resolved_at)
                            : 'No recovery recorded'}
                        </p>
                      </div>
                    </>
                  )}
                  <div className="panel-header">
                    <h3>Incident History</h3>

                    <select
                      aria-label="Filter incidents by status"
                      value={monitorIncidentFilter}
                      onChange={(event) =>
                        setMonitorIncidentFilter(
                          event.target.value as 'all' | 'open' | 'resolved',
                        )
                      }
                    >
                      <option value="all">All incidents</option>
                      <option value="open">Open incidents</option>
                      <option value="resolved">Resolved incidents</option>
                    </select>
                  </div>
                  {loadingMonitorIncidents ? (
                    <p className="subtitle">Loading incidents...</p>
                  ) : filteredMonitorIncidents.length === 0 ? (
                    <p className="subtitle">
                      {monitorIncidentFilter === 'all'
                        ? 'No incidents recorded for this website.'
                        : `No ${monitorIncidentFilter} incidents found.`}
                    </p>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Website</th>
                            <th>Status</th>
                            <th>Failure Count</th>
                            <th>Detected At</th>
                            <th>Last Failure</th>
                            <th>Recovery Detected</th>
                          </tr>
                        </thead>

                        <tbody>
                          {filteredMonitorIncidents.map((incident) => (
                            <tr key={incident.id}>
                              <td>{incident.url}</td>
                              <td>
                                <span className={`status-badge ${incident.status}`}>
                                  {incident.status}
                                </span>
                              </td>
                              <td>{incident.failure_count}</td>
                              <td>{formatDateTime(incident.detected_at)}</td>
                              <td>{formatDateTime(incident.last_failure_at)}</td>
                              <td>
                                {incident.resolved_at
                                  ? formatDateTime(incident.resolved_at)
                                  : 'Awaiting recovery'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
              {selectedMonitorUid && monitorHistory.length > 0 && (
                <div className="metric-grid">
                  <MetricCard
                    title="Total Checks"
                    value={String(totalMonitorChecks)}
                    change="Recorded checks"
                    icon="◉"
                    color="purple"
                  />

                  <MetricCard
                    title="Availability"
                    value={
                      monitorAvailability !== null
                        ? `${monitorAvailability.toFixed(1)}%`
                        : '—'
                    }
                    change={`${availableMonitorChecks} checks available`}
                    icon="✓"
                    color="green"
                  />

                  <MetricCard
                    title="Unavailable"
                    value={String(unavailableMonitorChecks)}
                    change="Failed checks"
                    icon="△"
                    color="orange"
                  />

                  <MetricCard
                    title="Avg Response"
                    value={
                      averageMonitorResponseTime !== null
                        ? `${averageMonitorResponseTime.toFixed(0)} ms`
                        : '—'
                    }
                    change="Successful response measurements"
                    icon="↗"
                    color="blue"
                  />
                </div>
              )}

              {monitorHistory.length > 0 && (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Website</th>
                        <th>Result</th>
                        <th>HTTP</th>
                        <th>Response time</th>
                        <th>Checked at</th>
                      </tr>
                    </thead>

                    <tbody>
                      {monitorHistory.map((check) => (
                        <tr key={check.id}>
                          <td>{check.url}</td>
                          <td>
                            {check.is_available ? 'Available' : 'Unavailable'}
                          </td>
                          <td>{check.status_code ?? '—'}</td>
                          <td>
                            {check.response_time_ms != null
                              ? `${check.response_time_ms} ms`
                              : '—'}
                          </td>
                          <td>
                            {formatDateTime(check.checked_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          )}
        {activeNav === 'Process Monitor' && (
          <section className="panel">
            <div className="panel-header">
              <div>
                <p className="eyebrow">PROCESS MONITOR</p>
                <h2>Process Monitoring Sessions</h2>
                <p className="subtitle">
                  Monitor process activity and changes from your desktop agent.
                </p>
                {processMonitorActionError && (
                  <div className="login-error">{processMonitorActionError}</div>
                )}
              </div>

              <button
                className="primary-button"
                type="button"
                onClick={() => {
                  setProcessMonitorFormOpen((current) => !current)
                  setCreateProcessMonitorError('')
                }}
              >
                + Create Monitor
              </button>
            </div>

            <div className="page-heading-actions">
              <select
                aria-label="Select process monitoring session"
                value={selectedProcessMonitorUid}
                onChange={(event) =>
                  setSelectedProcessMonitorUid(event.target.value)
                }
              >
                <option value="">Select a process monitoring session</option>
                {processMonitorSessions.map((session) => (
                  <option key={session.session_uid} value={session.session_uid}>
                    {session.name} — {session.status}
                  </option>
                ))}
              </select>

              <button
                className="primary-button"
                type="button"
                onClick={() => handleProcessMonitorAction('start')}
                disabled={
                  !selectedProcessMonitorUid ||
                  processMonitorActionLoading ||
                  processMonitorSessions.find(
                    (session) =>
                      session.session_uid === selectedProcessMonitorUid,
                  )?.status === 'running'
                }
              >
                Start
              </button>

              <button
                className="text-button"
                type="button"
                onClick={() => handleProcessMonitorAction('pause')}
                disabled={
                  !selectedProcessMonitorUid ||
                  processMonitorActionLoading ||
                  processMonitorSessions.find(
                    (session) =>
                      session.session_uid === selectedProcessMonitorUid,
                  )?.status !== 'running'
                }
              >
                Pause
              </button>

              <button
                className="text-button"
                type="button"
                onClick={() => handleProcessMonitorAction('resume')}
                disabled={
                  !selectedProcessMonitorUid ||
                  processMonitorActionLoading ||
                  processMonitorSessions.find(
                    (session) =>
                      session.session_uid === selectedProcessMonitorUid,
                  )?.status !== 'paused'
                }
              >
                Resume
              </button>

              <button
                className="text-button"
                type="button"
                onClick={() => handleProcessMonitorAction('stop')}
                disabled={
                  !selectedProcessMonitorUid ||
                  processMonitorActionLoading ||
                  processMonitorSessions.find(
                    (session) =>
                      session.session_uid === selectedProcessMonitorUid,
                  )?.status !== 'running'
                }
              >
                Stop
              </button>
            </div>
            {processMonitorFormOpen && (
              <form
                className="monitor-create-form"
                onSubmit={(event) => {
                  event.preventDefault()
                  handleCreateProcessMonitor()
                }}
              >
                <h3>Create Process Monitor</h3>

                <label>
                  Session name
                  <input
                    type="text"
                    value={processMonitorName}
                    onChange={(event) => setProcessMonitorName(event.target.value)}
                    placeholder="My Process Monitor"
                    maxLength={150}
                    required
                  />
                </label>

                <label>
                  Desktop agent
                  <select
                    value={selectedAgentId ?? ''}
                    onChange={(event) =>
                      setSelectedAgentId(
                        event.target.value ? Number(event.target.value) : null,
                      )
                    }
                    required
                  >
                    <option value="">Select an agent</option>
                    {agents.map((agent) => (
                      <option key={agent.id} value={agent.id}>
                        {agent.name} — {agent.hostname}
                      </option>
                    ))}
                  </select>
                </label>

                <label>
                  Monitoring interval (seconds)
                  <input
                    type="number"
                    value={processMonitorInterval}
                    onChange={(event) =>
                      setProcessMonitorInterval(event.target.value)
                    }
                    min={5}
                    max={3600}
                    step={1}
                    required
                  />
                </label>

                <h4>Monitoring options</h4>

                <label>
                  <input type="checkbox" checked={monitorCpu}
                    onChange={(event) => setMonitorCpu(event.target.checked)} />
                  Monitor CPU changes
                </label>

                <label>
                  <input type="checkbox" checked={monitorMemory}
                    onChange={(event) => setMonitorMemory(event.target.checked)} />
                  Monitor memory changes
                </label>

                <label>
                  <input type="checkbox" checked={monitorHealth}
                    onChange={(event) => setMonitorHealth(event.target.checked)} />
                  Monitor process health
                </label>

                <label>
                  <input type="checkbox" checked={trackNewProcesses}
                    onChange={(event) => setTrackNewProcesses(event.target.checked)} />
                  Track newly started processes
                </label>

                <label>
                  <input type="checkbox" checked={trackTerminatedProcesses}
                    onChange={(event) =>
                      setTrackTerminatedProcesses(event.target.checked)
                    } />
                  Track terminated processes
                </label>

                {createProcessMonitorError && (
                  <div className="login-error">{createProcessMonitorError}</div>
                )}

                <div className="page-heading-actions">
                  <button
                    className="primary-button"
                    type="submit"
                    disabled={creatingProcessMonitor || agents.length === 0}
                  >
                    {creatingProcessMonitor ? 'Creating...' : 'Create Monitor'}
                  </button>

                  <button
                    className="text-button"
                    type="button"
                    onClick={() => setProcessMonitorFormOpen(false)}
                    disabled={creatingProcessMonitor}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}
          {loadingProcessMonitor && (
            <p className="subtitle">Loading process monitoring data...</p>
          )}

          {processMonitorError && (
            <div className="login-error">{processMonitorError}</div>
          )}

          {!loadingProcessMonitor &&
            !processMonitorError &&
            processMonitorSessions.length === 0 && (
              <p className="subtitle">
                No process monitoring sessions found. Create a monitor to get started.
              </p>
            )}

          {processMonitorSessions.find(
            (session) => session.session_uid === selectedProcessMonitorUid,
          ) && (
            <>
              <div className="metric-grid">
                <MetricCard
                  title="Total Events"
                  value={String(processMonitorEvents.length)}
                  change="Latest 100 recorded events"
                  icon="◉"
                  color="purple"
                />

                <MetricCard
                  title="Monitoring Interval"
                  value={`${processMonitorSessions.find(
                    (session) => session.session_uid === selectedProcessMonitorUid,
                  )?.task_config.interval_seconds ?? 10} sec`}
                  change="Between snapshots"
                  icon="◷"
                  color="blue"
                />

                <MetricCard
                  title="Agent"
                  value={
                    agents.find(
                      (agent) =>
                        agent.id ===
                        processMonitorSessions.find(
                          (session) =>
                            session.session_uid === selectedProcessMonitorUid,
                        )?.agent_id,
                    )?.name ?? 'Unknown'
                  }
                  change="Connected desktop agent"
                  icon="⌘"
                  color="green"
                />

                <MetricCard
                  title="Session Status"
                  value={
                    processMonitorSessions.find(
                      (session) => session.session_uid === selectedProcessMonitorUid,
                    )?.status ?? 'Unknown'
                  }
                  change="Current state"
                  icon="◎"
                  color="orange"
                />
              </div>

              <div className="panel monitor-session-details">
                <div className="panel-header">
                  <div>
                    <p className="eyebrow">PROCESS EVENT HISTORY</p>
                    <h2>
                      {
                        processMonitorSessions.find(
                          (session) =>
                            session.session_uid === selectedProcessMonitorUid,
                        )?.name
                      }
                    </h2>
                  </div>
                  <button
                    className="text-button"
                    type="button"
                    onClick={handleExportProcessMonitorCsv}
                    disabled={
                      !selectedProcessMonitorUid ||
                      processMonitorActionLoading
                    }
                  >
                    Export CSV
                  </button>
                </div>
                <div className="process-event-filters">
                  <button
                    className={processEventFilter === 'all' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('all')}
                  >
                    All Events ({processMonitorEvents.length})
                  </button>

                  <button
                    className={processEventFilter === 'process_started' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_started')}
                  >
                    Started ({processMonitorEvents.filter(e => e.event_type === 'process_started').length})
                  </button>

                  <button
                    className={processEventFilter === 'process_terminated' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_terminated')}
                  >
                    Terminated ({processMonitorEvents.filter(e => e.event_type === 'process_terminated').length})
                  </button>

                  <button
                    className={processEventFilter === 'process_changed' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_changed')}
                  >
                    Changed ({processMonitorEvents.filter(e => e.event_type === 'process_changed').length})
                  </button>
                </div>

                {processMonitorEvents.length === 0 ? (
                  <p className="subtitle">
                    No process events recorded yet. Events will appear when monitored
                    processes change.
                  </p>
                ) : (
                  <div className="table-container process-event-table-container">
                    <table>
                      <thead>
                        <tr>
                          <th>Event</th>
                          <th>Process</th>
                          <th>PID</th>
                          <th>Recorded At</th>
                          <th>Changes</th>
                        </tr>
                      </thead>
                      <tbody>
                        {processMonitorEvents
                          .filter((event) =>
                            processEventFilter === 'all'
                              ? true
                              : event.event_type === processEventFilter,
                          )
                          .map((event) => (
                          <tr key={event.id}>
                            <td>
                              <span className={`status-badge ${event.event_type}`}>
                                {event.event_type.replaceAll('_', ' ')}
                              </span>
                            </td>
                            <td>{event.process_name}</td>
                            <td>{event.pid}</td>
                            <td>{formatDateTime(event.recorded_at)}</td>
                            <td>
                              <div className="process-event-changes">
                                {getProcessEventChanges(event).map((change, index) => (
                                  <span key={index}>{change}</span>
                                ))}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {/* ADD PAGINATION HERE */}
                <div className="process-event-pagination">
                  <span>
                    Showing {processEventPage * PROCESS_EVENTS_PER_PAGE + 1}–
                    {processEventPage * PROCESS_EVENTS_PER_PAGE + processMonitorEvents.length}
                    {' '}events · Page {processEventPage + 1}
                  </span>

                  <div>
                    <button
                      disabled={processEventPage === 0 || loadingProcessMonitor}
                      onClick={() => setProcessEventPage((page) => page - 1)}
                    >
                      ← Previous
                    </button>

                    <button
                      disabled={!hasMoreProcessEvents || loadingProcessMonitor}
                      onClick={() => setProcessEventPage((page) => page + 1)}
                    >
                      Next →
                    </button>
                  </div>
                </div>

              </div>
            </>
          )}
          </section>
        )}
        {activeNav === 'Activity Logs' && (
          <section className="panel activity-panel">
            <div className="panel-header">
              <div>
                <h2>Activity Logs</h2>
                <p>Latest 100 events for the selected agent</p>
              </div>

              <button
                className="text-button"
                onClick={() => setRefreshKey((current) => current + 1)}
              >
                Refresh
              </button>
            </div>

            <div className="activity-list">
              {loadingActivity ? (
                <p className="subtitle">Loading activity...</p>
              ) : activityError ? (
                <p className="subtitle">{activityError}</p>
              ) : activities.length === 0 ? (
                <p className="subtitle">No activity recorded yet.</p>
              ) : (
                activities.map((activity) => (
                  <div className="activity-item" key={activity.id}>
                    <div className="activity-item-content">
                      <strong>{activity.event_type}</strong>
                      <p>{activity.message}</p>
                      <small>
                        {formatDateTime(activity.created_at)}
                      </small>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        )}
        {activeNav === 'AI Assistant' && (
          <section className="panel ai-panel">
            <div className="panel-header ai-panel-header">
              <div>
                <h2>AI Assistant</h2>
                <p>Ask about your agents, system health, activity, sessions, incidents, and notifications.</p>
              </div>
              <span className="ai-readonly-badge">Read only</span>
            </div>

            <div className="ai-conversation" aria-live="polite" aria-busy={aiLoading}>
              {aiMessages.length === 0 ? (
                <div className="ai-empty-state">
                  <div className="ai-empty-icon" aria-hidden="true">✦</div>
                  <h3>What would you like to know?</h3>
                  <p>Your assistant uses the latest platform context to answer questions. It cannot change agent settings or perform actions.</p>
                  <div className="ai-suggestions">
                    {[
                      'Give me a summary of my desktop agents.',
                      'Are any of my agents offline?',
                      'Show me recent agent activity.',
                      'Are there any active website monitoring incidents?',
                      'Summarize my unread notifications.',
                      'Explain the current system resource usage.',
                    ].map((prompt) => (
                      <button className="ai-suggestion" key={prompt} type="button" disabled={aiLoading || !token} onClick={() => handleSendAIMessage(prompt)}>
                        {prompt}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="ai-message-list">
                  {aiMessages.map((message, index) => (
                    <div key={`${index}-${message.role}`} className={`ai-message ${message.role}`}>
                      <div className="ai-message-label">{message.role === 'user' ? 'You' : 'AI Assistant'}</div>
                      <div className="ai-message-content">
                        {message.role === 'assistant' ? (
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
                        ) : message.content}
                      </div>
                    </div>
                  ))}
                  {aiLoading && <div className="ai-loading" role="status"><span className="ai-spinner" />Thinking through your platform data…</div>}
                  <div ref={aiConversationEndRef} />
                </div>
              )}
            </div>

            {aiError && (
              <div className="ai-error" role="alert">
                <span>{aiError}</span>
                {aiFailedMessage && token && <button type="button" onClick={() => handleSendAIMessage(aiFailedMessage, true)} disabled={aiLoading}>Retry</button>}
              </div>
            )}

            <form className="ai-composer" onSubmit={(event) => { event.preventDefault(); void handleSendAIMessage() }}>
              <textarea
                className="ai-input"
                value={aiInput}
                onChange={(event) => setAiInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault()
                    void handleSendAIMessage()
                  }
                }}
                placeholder="Ask about your desktop agents…"
                aria-label="Message the AI Assistant"
                rows={2}
                disabled={aiLoading || !token}
              />
              <button className="primary-button ai-send-button" type="submit" disabled={!aiInput.trim() || aiLoading || !token}>
                {aiLoading ? 'Sending…' : 'Send'}
              </button>
              <span className="ai-input-hint">Enter to send · Shift + Enter for a new line</span>
            </form>
          </section>
        )}
        {activeNav !== 'Website Monitor' &&
          activeNav !== 'Activity Logs' &&
          activeNav !== 'AI Assistant' && (
          <>
          {dashboardError && (
            <div className="login-error">
              {dashboardError}
            </div>
          )}

          {loadingAgents && (
            <p className="subtitle">Loading registered agents...</p>
          )}

          {!loadingAgents && agents.length === 0 && (
            <div className="panel">
              <div className="panel-header">
                <div>
                  <h2>No agents registered</h2>
                  <p>
                    Register and connect a desktop agent to view its metrics
                    and process information here.
                  </p>
                </div>
              </div>
            </div>
          )}
          {activeNav === 'Overview' && (
            <>
          <section className="metric-grid">
            <MetricCard
              title="CPU Usage"
              value={
                dashboard?.metrics?.cpu_usage != null
                  ? `${dashboard.metrics.cpu_usage.toFixed(1)}%`
                  : '—'
              }
              change="From selected agent"
              icon="◉"
              color="purple"
            />

            <MetricCard
              title="Memory Usage"
              value={
                dashboard?.metrics?.memory_usage != null
                  ? `${dashboard.metrics.memory_usage.toFixed(1)}%`
                  : '—'
              }
              change={
                dashboard?.metrics?.memory_total != null &&
                dashboard.metrics.memory_available != null
                  ? `${formatBytesToGB(
                      dashboard.metrics.memory_total -
                        dashboard.metrics.memory_available,
                    )} of ${formatBytesToGB(
                      dashboard.metrics.memory_total,
                    )}`
                  : 'From selected agent'
              }
              icon="▥"
              color="blue"
            />

            <MetricCard
              title="Active Processes"
              value={
                dashboard ? String(dashboard.process_count) : '—'
              }
              change="Latest process snapshot"
              icon="▤"
              color="green"
            />

            <MetricCard
              title="Health Alerts"
              value={dashboard ? String(alertCount) : '—'}
              change="Warnings and critical processes"
              icon="△"
              color="orange"
            />
          </section>

          <section className="panel resource-history-panel">
            <div className="panel-header">
              <div>
                <h2>Resource Usage History</h2>
                <p>CPU, memory and disk usage over the latest 100 samples</p>
              </div>

              <button
                className="text-button"
                onClick={() => setRefreshKey((current) => current + 1)}
              >
                Refresh
              </button>
            </div>

            {loadingMetricsHistory ? (
              <p className="subtitle">Loading resource history...</p>
            ) : metricsHistoryError ? (
              <p className="subtitle">{metricsHistoryError}</p>
            ) : metricsHistory.length === 0 ? (
              <p className="subtitle">
                No resource history recorded yet.
              </p>
            ) : (
              <div style={{ width: '100%', height: 320 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={metricsHistory}>
                    <CartesianGrid strokeDasharray="3 3" />

                    <XAxis
                      dataKey="recorded_at"
                      tickFormatter={(value) => formatTime(String(value))}
                    />

                    <YAxis domain={[0, 100]} unit="%" />

                    <Tooltip
                      labelFormatter={(value) => formatDateTime(String(value))}
                      formatter={(value) => [
                        `${Number(value).toFixed(1)}%`,
                      ]}
                    />

                    <ChartLegend />

                    <Line
                      type="monotone"
                      dataKey="cpu_usage"
                      name="CPU"
                      stroke="#8b5cf6"
                      dot={false}
                    />

                    <Line
                      type="monotone"
                      dataKey="memory_usage"
                      name="Memory"
                      stroke="#3b82f6"
                      dot={false}
                    />

                    <Line
                      type="monotone"
                      dataKey="disk_usage"
                      name="Disk"
                      stroke="#f59e0b"
                      dot={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </section>
          </>
          )}
          {activeNav === 'Processes' && (
          <section className="content-grid">
            <div className="panel process-panel">
              <div className="panel-header">
                <div>
                  <h2>Process Monitor</h2>
                  <p>Processes from the selected agent's latest snapshot</p>
                </div>

                <button
                  className="text-button"
                  onClick={() => setActiveNav('Processes')}
                >
                  View all <span>→</span>
                </button>
              </div>

              <div className="process-toolbar">
                <input
                  className="search-input"
                  placeholder="Search processes..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />

                <select
                  value={filter}
                  onChange={(event) => setFilter(event.target.value)}
                >
                  <option value="All">All</option>
                  <option value="Healthy">Healthy</option>
                  <option value="Warning">Warning</option>
                  <option value="Critical">Critical</option>
                </select>
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>PROCESS</th>
                      <th>PID</th>
                      <th>CPU</th>
                      <th>MEMORY</th>
                      <th>HEALTH</th>
                    </tr>
                  </thead>

                  <tbody>
                    {filteredProcesses.map((process) => {
                      const health = normalizeHealth(process.health_status)
                      const healthLabel =
                        health === 'unknown'
                          ? 'Unknown'
                          : health.charAt(0).toUpperCase() + health.slice(1)

                      const detail =
                        process.health_reasons.length > 0
                          ? process.health_reasons.join(' · ')
                          : process.status || 'No health details reported'

                      return (
                        <tr
                          key={`${process.pid}-${process.name}`}
                          className="clickable-process-row"
                          onClick={() => setSelectedProcess(process)}
                        >
                          <td>
                            <div className="process-name">
                              <span className="process-symbol">▣</span>
                              <div>
                                <strong>{process.name}</strong>
                                <small>{detail}</small>
                              </div>
                            </div>
                          </td>

                          <td className="muted-cell">{process.pid}</td>
                          <td>{process.cpu_percent.toFixed(1)}%</td>
                          <td>
                            {(process.memory_rss / 1024 ** 2).toFixed(1)} MB
                          </td>
                          <td>
                            <HealthBadge status={healthLabel} />
                          </td>
                        </tr>
                      )
                    })}

                    {filteredProcesses.length === 0 && (
                      <tr>
                        <td colSpan={5} className="empty-state">
                          {loadingDashboard
                            ? 'Loading process data...'
                            : dashboard
                              ? 'No matching processes found.'
                              : 'No process snapshot available for this agent.'}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {selectedProcess && (
                <div className="process-details">
                  <div className="panel-header">
                    <div>
                      <h2>Process Details</h2>
                      <p>{selectedProcess.name}</p>
                    </div>

                    <button
                      className="text-button"
                      onClick={() => setSelectedProcess(null)}
                    >
                      Close
                    </button>
                  </div>

                  <div className="process-details-grid">
                    <div>
                      <span>Process ID</span>
                      <strong>{selectedProcess.pid}</strong>
                    </div>

                    <div>
                      <span>CPU Usage</span>
                      <strong>
                        {selectedProcess.cpu_percent.toFixed(1)}%
                      </strong>
                    </div>

                    <div>
                      <span>Memory Usage</span>
                      <strong>
                        {(selectedProcess.memory_rss / 1024 ** 2).toFixed(1)} MB
                      </strong>
                    </div>

                    <div>
                      <span>Status</span>
                      <strong>{selectedProcess.status || 'Unknown'}</strong>
                    </div>

                    <div>
                      <span>Started</span>
                      <strong>
                        {selectedProcess.create_time
                          ? new Date(
                              selectedProcess.create_time * 1000,
                            ).toLocaleString()
                          : 'Unknown'}
                      </strong>
                    </div>

                    <div>
                      <span>Health</span>
                      <strong>
                        {selectedProcess.health_status || 'Unknown'}
                      </strong>
                    </div>
                  </div>

                  <div className="process-health-reasons">
                    <strong>Health Details</strong>
                    <p>
                      {selectedProcess.health_reasons.length > 0
                        ? selectedProcess.health_reasons.join(' · ')
                        : 'No health issues reported.'}
                    </p>
                  </div>
                  <div className="process-actions">
                    <button
                      className="text-button"
                      onClick={handleStopProcess}
                      disabled={selectedProcess.create_time === null}
                    >
                      Stop Process
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="side-panels">
              <div className="panel health-panel">
                <div className="panel-header">
                  <div>
                    <h2>Health Overview</h2>
                    <p>Health status of reported processes</p>
                  </div>
                </div>

                <div className="health-summary">
                  <div className="health-ring">
                    <strong>{healthyCount}</strong>
                    <span>healthy</span>
                  </div>

                  <div className="health-legend">
                    <Legend
                      color="green"
                      label="Healthy"
                      value={String(healthyCount)}
                    />
                    <Legend
                      color="orange"
                      label="Warning"
                      value={String(warningCount)}
                    />
                    <Legend
                      color="red"
                      label="Critical"
                      value={String(criticalCount)}
                    />
                  </div>
                </div>
              </div>

              <div className="panel activity-panel">
                <div className="panel-header">
                  <div>
                    <h2>Recent Activity</h2>
                    <p>Agent event history</p>
                  </div>

                  <button
                    className="text-button"
                    onClick={() => setActiveNav('Activity Logs')}
                  >
                    View all
                  </button>
                </div>

                <div className="activity-list">
                  {loadingActivity ? (
                    <p className="subtitle">Loading activity...</p>
                  ) : activityError ? (
                    <p className="subtitle">{activityError}</p>
                  ) : activities.length === 0 ? (
                    <p className="subtitle">No activity recorded yet.</p>
                  ) : (
                    activities.map((activity) => (
                      <div className="activity-item" key={activity.id}>
                        <div className="activity-item-content">
                          <strong>{activity.event_type}</strong>
                          <p>{activity.message}</p>
                          <small>
                            {formatDateTime(activity.created_at)}
                          </small>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </section>
          )}

          {activeNav === 'Health Monitor' && (
            <section className="health-monitor-page">
              <div className="metric-grid">
                <MetricCard
                  title="Healthy Processes"
                  value={String(healthyCount)}
                  change="Running normally"
                  icon="✓"
                  color="green"
                />

                <MetricCard
                  title="Warning Processes"
                  value={String(warningCount)}
                  change="Need attention"
                  icon="△"
                  color="orange"
                />

                <MetricCard
                  title="Critical Processes"
                  value={String(criticalCount)}
                  change="Unhealthy processes"
                  icon="!"
                  color="red"
                />

                <MetricCard
                  title="Total Processes"
                  value={String(processes.length)}
                  change="Latest process snapshot"
                  icon="▤"
                  color="blue"
                />
              </div>

              <section className="panel">
                <div className="panel-header">
                  <div>
                    <h2>Process Health Details</h2>
                    <p>
                      Health status and reasons reported by your desktop agent
                    </p>
                  </div>
                </div>

                {loadingDashboard ? (
                  <p className="subtitle">Loading process health...</p>
                ) : !dashboard ? (
                  <p className="subtitle">
                    No process health data available for this agent.
                  </p>
                ) : processes.length === 0 ? (
                  <p className="subtitle">
                    No processes were reported in the latest snapshot.
                  </p>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Process</th>
                          <th>PID</th>
                          <th>CPU</th>
                          <th>Memory</th>
                          <th>Health</th>
                          <th>Health Details</th>
                        </tr>
                      </thead>

                      <tbody>
                        {processes.map((process) => {
                          const health = normalizeHealth(
                            process.health_status,
                          )

                          const healthLabel =
                            health === 'unknown'
                              ? 'Unknown'
                              : health.charAt(0).toUpperCase() +
                                health.slice(1)

                          const details =
                            process.health_reasons.length > 0
                              ? process.health_reasons.join(' · ')
                              : 'No health issues reported.'

                          return (
                            <tr
                              key={`${process.pid}-${process.name}`}
                            >
                              <td>
                                <strong>{process.name}</strong>
                              </td>
                              <td>{process.pid}</td>
                              <td>
                                {process.cpu_percent.toFixed(1)}%
                              </td>
                              <td>
                                {(
                                  process.memory_rss /
                                  1024 ** 2
                                ).toFixed(1)} MB
                              </td>
                              <td>
                                <HealthBadge status={healthLabel} />
                              </td>
                              <td>{details}</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </section>
          )}
          {activeNav === 'Reports' && (
            <section className="reports-page">
              <div className="metric-grid">
                <MetricCard
                  title="Average CPU"
                  value={averageCpu !== null ? `${averageCpu.toFixed(1)}%` : '—'}
                  change="From recorded samples"
                  icon="◉"
                  color="purple"
                />

                <MetricCard
                  title="Average Memory"
                  value={averageMemory !== null ? `${averageMemory.toFixed(1)}%` : '—'}
                  change="From recorded samples"
                  icon="▥"
                  color="blue"
                />

                <MetricCard
                  title="Average Disk"
                  value={averageDisk !== null ? `${averageDisk.toFixed(1)}%` : '—'}
                  change="From recorded samples"
                  icon="▤"
                  color="green"
                />

                <MetricCard
                  title="Health Alerts"
                  value={dashboard ? String(alertCount) : '—'}
                  change="Warnings and critical processes"
                  icon="△"
                  color="orange"
                />
              </div>

              <section className="panel">
                <div className="panel-header">
                  <div>
                    <h2>Resource Usage Report</h2>
                    <p>Latest recorded CPU, memory and disk measurements</p>
                  </div>
                </div>

                {loadingMetricsHistory ? (
                  <p className="subtitle">Loading report data...</p>
                ) : metricsHistoryError ? (
                  <p className="subtitle">{metricsHistoryError}</p>
                ) : metricsHistory.length === 0 ? (
                  <p className="subtitle">No resource history is available yet.</p>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Recorded At</th>
                          <th>CPU</th>
                          <th>Memory</th>
                          <th>Disk</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[...metricsHistory].reverse().slice(0, 10).map((item) => (
                          <tr key={item.id}>
                            <td>{formatDateTime(item.recorded_at)}</td>
                            <td>{item.cpu_usage.toFixed(1)}%</td>
                            <td>{item.memory_usage.toFixed(1)}%</td>
                            <td>{item.disk_usage.toFixed(1)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="panel">
                <div className="panel-header">
                  <div>
                    <h2>Recent Activity Report</h2>
                    <p>Recent events recorded for the selected desktop agent</p>
                  </div>
                </div>

                {loadingActivity ? (
                  <p className="subtitle">Loading activity report...</p>
                ) : activityError ? (
                  <p className="subtitle">{activityError}</p>
                ) : activities.length === 0 ? (
                  <p className="subtitle">No activity records are available yet.</p>
                ) : (
                  <div className="activity-list">
                    {activities.slice(0, 10).map((activity) => (
                      <div className="activity-item" key={activity.id}>
                        <div className="activity-item-content">
                          <strong>{activity.event_type}</strong>
                          <p>{activity.message}</p>
                          <small>
                            {formatDateTime(activity.created_at)}
                          </small>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </section>
          )}

          <footer className="dashboard-footer">
            <span>
              <span className="online-dot" />
              Agent status: {selectedAgent?.status ?? 'Not connected'}
            </span>
            <span>
              {dashboard?.metrics?.recorded_at
                ? `Metrics recorded: ${formatDateTime(dashboard.metrics.recorded_at)}`
                : 'Waiting for agent metrics'}
            </span>
          </footer>
          </>
        )}
        </div>
      </main>
    </div>
  )
}

function MetricCard({
  title,
  value,
  change,
  icon,
  color,
}: {
  title: string
  value: string
  change: string
  icon: string
  color: string
}) {
  return (
    <div className="metric-card">
      <div className={`metric-icon ${color}`}>{icon}</div>
      <p>{title}</p>
      <div className="metric-value">{value}</div>
      <span className="metric-change">{change}</span>
    </div>
  )
}

function HealthBadge({ status }: { status: string }) {
  return (
    <span className={`health-badge ${status.toLowerCase()}`}>
      <span />
      {status}
    </span>
  )
}

function Legend({
  color,
  label,
  value,
}: {
  color: string
  label: string
  value: string
}) {
  return (
    <div className="legend-item">
      <span className={`legend-dot ${color}`} />
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

export default App
