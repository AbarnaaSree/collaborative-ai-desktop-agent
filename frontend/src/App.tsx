
import { useEffect, useRef, useState } from 'react'
import './App.css'
import Login from './Login'
import AppShell from './components/layout/AppShell'
import DashboardPage from './components/dashboard/DashboardPage'
import type { ActivityLog, Agent, DashboardOverview, DashboardProcess, ResourceMetric } from './components/dashboard/types'
import HealthBadge from './components/ui/HealthBadge'
import MetricCard from './components/ui/MetricCard'
import { AgentsPage, IncidentsPage, SessionsPage } from './components/dashboard/OperationsPages'
import { API_SESSION_EXPIRED_EVENT, apiRequest, apiPostRequest } from './api'
import { ArrowDown, ArrowUp, Cpu, Globe2, MemoryStick, Search } from 'lucide-react'
import { ActivityLogsPage, AssistantPage, ReportsPage } from './components/dashboard/InsightsPages'
import { ApprovalsPage, CapabilityRegistryPage, NotificationsPage, TeamsPage } from './components/dashboard/WorkspacePages'
import { AccountPage, SettingsPage } from './components/dashboard/AccountPages'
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

const SIDEBAR_PREFERENCE_KEY = 'orbit.sidebar.collapsed'

function readSidebarPreference(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_PREFERENCE_KEY) === 'true'
  } catch {
    return false
  }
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

interface AIChatMessage {
  role: 'user' | 'assistant'
  content: string
}

function App() {
  const [activeNav, setActiveNav] = useState('Overview')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(readSidebarPreference)
  const [sidebarPreferenceError, setSidebarPreferenceError] = useState('')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('All')
  const [selectedProcess, setSelectedProcess] =
    useState<DashboardProcess | null>(null)
  const [processSort, setProcessSort] = useState<{ key: 'name' | 'pid' | 'cpu_percent' | 'memory_rss'; direction: 'asc' | 'desc' }>({ key: 'cpu_percent', direction: 'desc' })
  const [stopProcessState, setStopProcessState] = useState<{ status: 'processing' | 'succeeded' | 'failed' | 'pending'; message: string } | null>(null)
  const stopProcessLock = useRef(false)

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
  const [monitorActionSuccess, setMonitorActionSuccess] = useState('')
  const monitorActionLock = useRef(false)
  const [monitorFormOpen, setMonitorFormOpen] = useState(false)
  const [monitorName, setMonitorName] = useState('')
  const [monitorUrl, setMonitorUrl] = useState('')
  const [monitorInterval, setMonitorInterval] = useState('60')
  const [creatingMonitor, setCreatingMonitor] = useState(false)
  const createMonitorLock = useRef(false)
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
  const [processMonitorOperation, setProcessMonitorOperation] = useState<'start' | 'pause' | 'resume' | 'stop' | 'export' | null>(null)
  const [processMonitorActionError, setProcessMonitorActionError] = useState('')
  const [processMonitorActionSuccess, setProcessMonitorActionSuccess] = useState('')
  const processMonitorActionLock = useRef(false)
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
  const [aiCanRetry, setAiCanRetry] = useState(false)
  const [aiServiceState, setAiServiceState] = useState<'unchecked' | 'checking' | 'responded' | 'failed'>('unchecked')
  const [aiResponseModel, setAiResponseModel] = useState<string | null>(null)
  const aiRequestLock = useRef(false)

  const [token, setToken] = useState(
    () => sessionStorage.getItem('access_token') || '',
  )

  function handleSidebarPreferenceChange(collapsed: boolean) {
    setSidebarCollapsed(collapsed)
    try {
      localStorage.setItem(SIDEBAR_PREFERENCE_KEY, String(collapsed))
      setSidebarPreferenceError('')
    } catch {
      setSidebarPreferenceError('The preference changed for this session, but browser storage is unavailable so it could not be saved.')
    }
  }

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
    setAiCanRetry(false)
    setAiServiceState('unchecked')
    setAiResponseModel(null)
  }

  useEffect(() => {
    const expireSession = () => handleLogout()
    window.addEventListener(API_SESSION_EXPIRED_EVENT, expireSession)
    return () => window.removeEventListener(API_SESSION_EXPIRED_EVENT, expireSession)
  }, [token])

  async function handleSendAIMessage(messageOverride?: string, isRetry = false) {
    const message = (messageOverride ?? aiInput).trim()

    if (!message || !token || aiLoading || aiRequestLock.current) return

    aiRequestLock.current = true
    setAiInput('')
    setAiError('')
    setAiFailedMessage('')
    setAiCanRetry(false)
    setAiServiceState('checking')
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
      setAiCanRetry(false)
      setAiResponseModel(response.model)
      setAiServiceState('responded')
    } catch (error) {
      const status = error instanceof Error
        ? (error as Error & { status?: number }).status
        : undefined
      setAiServiceState('failed')
      if (status === 401) {
        handleLogout()
        setAiError('Your session has expired. Please sign in again to continue.')
        setAiInput('')
        setAiFailedMessage('')
        setAiCanRetry(false)
      } else if (status === 403) {
        setAiError('You do not have permission to use the AI Assistant.')
        setAiFailedMessage('')
        setAiCanRetry(false)
      } else if (status === 502 || status === 503 || status === 504) {
        setAiError('The AI service is temporarily unavailable. Please try again shortly.')
        setAiFailedMessage(message)
        setAiCanRetry(true)
      } else {
        setAiError(error instanceof Error ? error.message : 'Unable to get an AI response. Please try again.')
        setAiFailedMessage(message)
        setAiCanRetry(status === undefined || status === 408 || status === 429 || (status !== undefined && status >= 500))
      }
      if (status !== 401 && status !== 403) setAiInput(message)
    } finally {
      aiRequestLock.current = false
      setAiLoading(false)
    }
  }

  async function handleCreateMonitor() {
    if (!token || creatingMonitor || createMonitorLock.current) return

    setCreateMonitorError('')
    setMonitorActionError('')
    setMonitorActionSuccess('')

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

    createMonitorLock.current = true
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
      setMonitorActionSuccess('Website monitor created and started.')
    } catch (error) {
      setCreateMonitorError(
        error instanceof Error ? error.message : 'Failed to create monitor.',
      )
    } finally {
      createMonitorLock.current = false
      setCreatingMonitor(false)
    }
  }

  async function handleStopProcess() {
    if (
      stopProcessState?.status === 'processing' ||
      stopProcessLock.current ||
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

    stopProcessLock.current = true
    setStopProcessState({ status: 'processing', message: `Waiting for the agent to stop ${selectedProcess.name}…` })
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
          setStopProcessState({ status: 'succeeded', message: command.result_message || 'Process stopped successfully.' })
          setRefreshKey((current) => current + 1)
          return
        }

        if (command.status === 'failed') {
          setStopProcessState({ status: 'failed', message: command.result_message || 'Failed to stop the process.' })
          setRefreshKey((current) => current + 1)
          return
        }
      }

      setStopProcessState({ status: 'pending', message: 'The stop command is still pending. Refresh the process list later to check.' })

      setRefreshKey((current) => current + 1)
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to queue or check the stop request.'
      const status = error instanceof Error ? (error as Error & { status?: number }).status : undefined
      setStopProcessState({
        status: 'failed',
        message: status === 404
          ? `${message}. The backend uses this response for both a missing agent and denied access; no approval request was created.`
          : message,
      })
    } finally {
      stopProcessLock.current = false
      setStopProcessState((current) => current?.status === 'processing' ? null : current)
    }
  }

  async function handleMonitorAction(
    action: 'start' | 'pause' | 'resume' | 'stop',
    targetUid = selectedMonitorUid,
  ) {
    if (!token || !targetUid || monitorActionLock.current) return

    monitorActionLock.current = true
    setMonitorActionError('')
    setMonitorActionSuccess('')
    setMonitorActionLoading(true)

    try {
      const updatedSession = await apiPostRequest<WebsiteMonitorSession>(
        `/sessions/${targetUid}/${action}`,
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

      setMonitorActionSuccess(`Monitor ${action} completed. Status: ${updatedSession.status}.`)
      setMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setMonitorActionError(
        error instanceof Error
          ? error.message
          : `Failed to ${action} monitor.`,
      )
    } finally {
      monitorActionLock.current = false
      setMonitorActionLoading(false)
    }
  }

  async function handleCreateProcessMonitor() {
    if (!token || creatingProcessMonitor) return

    setCreateProcessMonitorError('')
    setProcessMonitorActionError('')
    setProcessMonitorActionSuccess('')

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
      setProcessMonitorActionSuccess('Process monitor created and started.')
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
    targetUid = selectedProcessMonitorUid,
  ) {
    if (!token || !targetUid || processMonitorActionLock.current) return

    processMonitorActionLock.current = true
    setProcessMonitorOperation(action)
    setProcessMonitorActionError('')
    setProcessMonitorActionSuccess('')
    setProcessMonitorActionLoading(true)

    try {
      const updatedSession = await apiPostRequest<ProcessMonitorSession>(
        `/sessions/${targetUid}/${action}`,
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

      setProcessMonitorActionSuccess(`Monitor ${action} completed. Status: ${updatedSession.status}.`)
      setProcessMonitorRefreshKey((current) => current + 1)
    } catch (error) {
      setProcessMonitorActionError(
        error instanceof Error
          ? error.message
          : `Failed to ${action} process monitor.`,
      )
    } finally {
      processMonitorActionLock.current = false
      setProcessMonitorOperation(null)
      setProcessMonitorActionLoading(false)
    }
  }

  async function handleExportProcessMonitorCsv() {
    if (!token || !selectedProcessMonitorUid || processMonitorActionLock.current) return

    processMonitorActionLock.current = true
    setProcessMonitorOperation('export')
    setProcessMonitorActionError('')
    setProcessMonitorActionSuccess('')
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
      setProcessMonitorActionSuccess(`Exported ${filteredEvents.length} ${filteredEvents.length === 1 ? 'event' : 'events'} to CSV.`)
    } catch (error) {
      setProcessMonitorActionError(
        error instanceof Error
          ? error.message
          : 'Failed to export process-monitor events.',
      )
    } finally {
      processMonitorActionLock.current = false
      setProcessMonitorOperation(null)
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
  }, [token, refreshKey])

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
  }, [token, monitorRefreshKey])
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
      || String(process.pid).includes(search.trim())

    const health = normalizeHealth(process.health_status)
    const matchesFilter = filter === 'All' || health === filter.toLowerCase()

    return matchesSearch && matchesFilter
  }).sort((left, right) => {
    const { key, direction } = processSort
    const comparison = key === 'name'
      ? left.name.localeCompare(right.name)
      : left[key] - right[key]
    return direction === 'asc' ? comparison : -comparison
  })

  function toggleProcessSort(key: typeof processSort.key) {
    setProcessSort((current) => ({
      key,
      direction: current.key === key && current.direction === 'asc' ? 'desc' : 'asc',
    }))
  }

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
  const totalMonitorChecks = monitorHistory.length

  const availableMonitorChecks = monitorHistory.filter(
    (check) => check.is_available,
  ).length

  const unavailableMonitorChecks =
    totalMonitorChecks - availableMonitorChecks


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
  const monitorCanStart = ['created', 'stopped', 'failed'].includes(selectedMonitorSession?.status ?? '')
  const monitorCanPause = selectedMonitorSession?.status === 'running'
  const monitorCanResume = selectedMonitorSession?.status === 'paused'
  const monitorCanStop = ['created', 'running', 'paused'].includes(selectedMonitorSession?.status ?? '')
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
  const selectedProcessMonitorSession = processMonitorSessions.find(
    (session) => session.session_uid === selectedProcessMonitorUid,
  )
  const selectedProcessMonitorAgent = agents.find(
    (agent) => agent.id === selectedProcessMonitorSession?.agent_id,
  )
  const processMonitorCanStart = ['created', 'stopped', 'failed'].includes(selectedProcessMonitorSession?.status ?? '')
  const processMonitorCanPause = selectedProcessMonitorSession?.status === 'running'
  const processMonitorCanResume = selectedProcessMonitorSession?.status === 'paused'
  const processMonitorCanStop = ['created', 'running', 'paused'].includes(selectedProcessMonitorSession?.status ?? '')
  const processMonitorTrackingOptions = selectedProcessMonitorSession ? [
    ['CPU changes', selectedProcessMonitorSession.task_config.monitor_cpu],
    ['Memory changes', selectedProcessMonitorSession.task_config.monitor_memory],
    ['Process health', selectedProcessMonitorSession.task_config.monitor_health],
    ['New processes', selectedProcessMonitorSession.task_config.track_new_processes],
    ['Terminated processes', selectedProcessMonitorSession.task_config.track_terminated_processes],
  ] as const : []
  const filteredProcessMonitorEvents = processMonitorEvents.filter((event) =>
    processEventFilter === 'all' || event.event_type === processEventFilter,
  )

  if (!token) {
    return <Login onLogin={handleLogin} />
  }

  return (
    <AppShell
      activePage={activeNav}
      agents={agents}
      selectedAgentId={selectedAgentId}
      onNavigate={setActiveNav}
      onSelectAgent={(agentId) => {
        setSelectedAgentId(agentId)
        setSelectedProcess(null)
        setStopProcessState(null)
      }}
      onLogout={handleLogout}
      sidebarCollapsed={sidebarCollapsed}
      onSidebarCollapsedChange={handleSidebarPreferenceChange}
    >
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
              <h1>{activeNav === 'Overview' ? 'Dashboard' : activeNav === 'Health Monitor' ? 'System Health' : activeNav === 'Profile' ? 'Account' : activeNav}</h1>
              <p className="subtitle">
                {activeNav === 'Overview'
                  ? selectedAgent
                    ? `Current metrics, process health and activity for ${selectedAgent.name}.`
                    : 'Select an agent to review its metrics, process health and activity.'
                  : activeNav === 'AI Assistant'
                  ? 'Ask questions and get assistance powered by AI.'
                  : activeNav === 'Website Monitor'
                    ? 'View website monitoring sessions and their check history.'
                    : activeNav === 'Process Monitor'
                      ? 'Track process activity, resource changes, and process events from your desktop agent.'
                      : activeNav === 'Agents'
                        ? 'Review registered desktop agents, connectivity, and available system details.'
                        : activeNav === 'Sessions'
                          ? 'Manage process and website monitoring sessions in one place.'
                          : activeNav === 'Incidents'
                            ? 'Review website-monitor incidents across your available monitoring sessions.'
                            : activeNav === 'Teams'
                              ? 'Manage team membership and review access roles.'
                              : activeNav === 'Approvals'
                                ? 'Review approval requests and decide only when authorized.'
                                : activeNav === 'Notifications'
                                  ? 'Review notifications and manage their read state.'
                                  : activeNav === 'Capability Registry'
                                    ? 'Browse registered capabilities and agent-reported assignments.'
                                    : activeNav === 'Profile'
                                      ? 'Review account identity, sign-in status, and available account actions.'
                                      : activeNav === 'Settings'
                                        ? 'Manage application preferences available in this workspace.'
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

              {activeNav !== 'Profile' && activeNav !== 'Settings' && <button
                className="primary-button"
                onClick={() => {
                  if (activeNav === 'Website Monitor') {
                    setMonitorRefreshKey((current) => current + 1)
                  } else if (activeNav === 'Process Monitor') {
                    setProcessMonitorRefreshKey((current) => current + 1)
                  } else if (activeNav === 'Sessions' || activeNav === 'Incidents') {
                    setMonitorRefreshKey((current) => current + 1)
                    setProcessMonitorRefreshKey((current) => current + 1)
                  } else {
                    setRefreshKey((current) => current + 1)
                  }
                }}
                disabled={activeNav === 'Website Monitor' ? loadingMonitor : activeNav === 'Process Monitor' ? loadingProcessMonitor : activeNav === 'Agents' ? loadingAgents : activeNav === 'Sessions' ? loadingMonitor || loadingProcessMonitor : activeNav === 'Incidents' ? loadingMonitor || loadingMonitorIncidents : loadingDashboard}
              >
                ↻ {(activeNav === 'Website Monitor' ? loadingMonitor : activeNav === 'Process Monitor' ? loadingProcessMonitor : activeNav === 'Agents' ? loadingAgents : activeNav === 'Sessions' ? loadingMonitor || loadingProcessMonitor : activeNav === 'Incidents' ? loadingMonitor || loadingMonitorIncidents : loadingDashboard)
                  ? 'Refreshing...'
                  : activeNav === 'Website Monitor'
                    ? 'Refresh monitor data'
                    : activeNav === 'Process Monitor'
                      ? 'Refresh events'
                      : activeNav === 'Agents'
                        ? 'Refresh agents'
                        : activeNav === 'Sessions'
                          ? 'Refresh sessions'
                          : activeNav === 'Incidents'
                            ? 'Refresh incidents'
                            : ['Teams', 'Approvals', 'Notifications', 'Capability Registry'].includes(activeNav)
                              ? 'Refresh workspace data'
                    : activeNav === 'Activity Logs'
                      ? 'Refresh activity'
                      : activeNav === 'Processes'
                        ? 'Refresh processes'
                        : activeNav === 'Health Monitor'
                          ? 'Refresh health'
                          : activeNav === 'Reports'
                            ? 'Refresh reports'
                            : 'Refresh overview'}
              </button>}
              </>
            )}
            </div>
          </section>

          {activeNav === 'Agents' && <AgentsPage
            agents={agents}
            selectedAgentId={selectedAgentId}
            selectedDashboard={dashboard}
            loading={loadingAgents}
            error={dashboardError}
            onSelectAgent={(agentId) => {
              setSelectedAgentId(agentId)
              setSelectedProcess(null)
              setStopProcessState(null)
            }}
          />}

          {activeNav === 'Sessions' && <SessionsPage
            processSessions={processMonitorSessions}
            websiteSessions={monitorSessions}
            agents={agents}
            loading={loadingProcessMonitor || loadingMonitor}
            errors={[processMonitorError, monitorError].filter(Boolean)}
            actionLoading={processMonitorActionLoading || monitorActionLoading}
            actionError={processMonitorActionError || monitorActionError}
            actionSuccess={processMonitorActionSuccess || monitorActionSuccess}
            onAction={(kind, uid, action) => {
              setProcessMonitorActionError('')
              setProcessMonitorActionSuccess('')
              setMonitorActionError('')
              setMonitorActionSuccess('')
              if (kind === 'process_monitor') handleProcessMonitorAction(action, uid)
              else handleMonitorAction(action, uid)
            }}
            onCreate={(kind) => {
              if (kind === 'process_monitor') {
                setProcessMonitorFormOpen(true)
                setActiveNav('Process Monitor')
              } else {
                setMonitorFormOpen(true)
                setActiveNav('Website Monitor')
              }
            }}
          />}

          {activeNav === 'Incidents' && <IncidentsPage
            token={token}
            sessions={monitorSessions}
            sessionsLoading={loadingMonitor}
            sessionsError={monitorError}
            refreshKey={monitorRefreshKey}
          />}

          {activeNav === 'Teams' && <TeamsPage token={token} refreshKey={refreshKey} />}
          {activeNav === 'Approvals' && <ApprovalsPage token={token} agents={agents} refreshKey={refreshKey} />}
          {activeNav === 'Notifications' && <NotificationsPage token={token} agents={agents} refreshKey={refreshKey} />}
          {activeNav === 'Capability Registry' && <CapabilityRegistryPage token={token} agents={agents} refreshKey={refreshKey} />}
          {activeNav === 'Profile' && <AccountPage token={token} onSignOut={handleLogout} />}
          {activeNav === 'Settings' && <SettingsPage
            sidebarCollapsed={sidebarCollapsed}
            onSidebarCollapsedChange={handleSidebarPreferenceChange}
            persistenceError={sidebarPreferenceError}
          />}

          {activeNav === 'Website Monitor' && (
            <section className="panel website-monitor-console">
              <div className="website-monitor-toolbar">
                <div className="website-monitor-toolbar-top">
                  <div>
                    <p className="process-kicker">WEBSITE MONITOR</p>
                    <h2>Website checks and reliability</h2>
                    <p className="subtitle">Review website availability, response performance, and incidents for your monitoring sessions.</p>
                  </div>

                  <button
                    className="primary-button"
                    type="button"
                    onClick={() => {
                      setMonitorFormOpen((current) => !current)
                    setCreateMonitorError('')
                    setMonitorActionError('')
                    setMonitorActionSuccess('')
                    }}
                  disabled={creatingMonitor}
                  >
                    {monitorFormOpen ? 'Close form' : '+ Create monitor'}
                  </button>
                </div>

                {monitorActionError && <div className="wm-feedback error" role="alert">{monitorActionError}</div>}
                {monitorActionSuccess && <div className="wm-feedback success" role="status">{monitorActionSuccess}</div>}

                <div className="wm-agent-context">
                  <div className="wm-context-mark"><Globe2 size={17} /></div>
                  <div><span>WORKSPACE AGENT</span><strong>{selectedAgent?.name ?? 'No desktop agent selected'}</strong><small>{selectedAgent?.hostname ?? 'Select an agent in the workspace header'}</small></div>
                  {selectedMonitorSession?.task_config.url && <div className="wm-context-target"><span>MONITORED TARGET</span><strong title={selectedMonitorSession.task_config.url}>{selectedMonitorSession.task_config.url}</strong></div>}
                  {selectedMonitorSession && <span className={`wm-status-pill ${selectedMonitorSession.status.toLowerCase()}`}><i />{selectedMonitorSession.status}</span>}
                </div>

                <div className="website-monitor-controls wm-session-controls">
                  <select
                    aria-label="Select website monitoring session"
                    value={selectedMonitorUid}
                    disabled={monitorActionLoading}
                    onChange={(event) => { setSelectedMonitorUid(event.target.value); setMonitorActionError(''); setMonitorActionSuccess('') }}
                  >
                    <option value="">Select a monitoring session</option>
                    {monitorSessions.map((session) => (
                      <option key={session.session_uid} value={session.session_uid}>
                        {session.name} — {session.status}
                      </option>
                    ))}
                  </select>

                  <div className="website-monitor-actions wm-session-actions">
                    {monitorCanStart && <button className="primary-button" type="button" onClick={() => handleMonitorAction('start')} disabled={monitorActionLoading}>{monitorActionLoading ? 'Starting...' : selectedMonitorSession?.status === 'failed' ? 'Restart monitor' : 'Start'}</button>}
                    {monitorCanPause && <button className="text-button" type="button" onClick={() => handleMonitorAction('pause')} disabled={monitorActionLoading}>{monitorActionLoading ? 'Pausing...' : 'Pause'}</button>}
                    {monitorCanResume && <button className="primary-button" type="button" onClick={() => handleMonitorAction('resume')} disabled={monitorActionLoading}>{monitorActionLoading ? 'Resuming...' : 'Resume'}</button>}
                    {monitorCanStop && <button className="wm-stop-button" type="button" onClick={() => handleMonitorAction('stop')} disabled={monitorActionLoading}>{monitorActionLoading ? 'Stopping...' : 'Stop'}</button>}
                    {!selectedMonitorSession && <span className="wm-control-hint">Select a session to view available controls.</span>}

                    <button
                      className="text-button wm-export-button"
                      type="button"
                      onClick={handleExportMonitorCsv}
                      disabled={!selectedMonitorUid || monitorHistory.length === 0 || monitorActionLoading || loadingMonitor}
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
                  <div className="wm-form-heading"><span className="process-kicker">NEW SESSION</span><h3>Create website monitor</h3><p>Set a target and polling interval. The session starts after it is created.</p></div>
                  <div className="wm-form-grid">
                  <label>
                    <span>Monitor name</span>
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
                    <span>Website URL</span>
                    <input
                      type="url"
                      value={monitorUrl}
                      onChange={(event) => setMonitorUrl(event.target.value)}
                      placeholder="https://example.com"
                      required
                    />
                    <small>Enter the full URL, including http:// or https://.</small>
                  </label>

                  <label>
                    <span>Check interval</span>
                    <input
                      type="number"
                      value={monitorInterval}
                      onChange={(event) => setMonitorInterval(event.target.value)}
                      min={5}
                      max={3600}
                      step={1}
                      required
                    />
                    <small>Choose an interval from 5 to 3600 seconds.</small>
                  </label>
                  </div>

                  {createMonitorError && (
                    <div className="wm-feedback error" role="alert">{createMonitorError}</div>
                  )}

                  <div className="page-heading-actions">
                    <button
                      className="primary-button"
                      type="submit"
                      disabled={creatingMonitor}
                    >
                      {creatingMonitor ? 'Creating...' : 'Create monitor'}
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
              {loadingMonitor && monitorSessions.length === 0 && <div className="wm-page-state" role="status"><span className="dashboard-loader" />Loading monitor sessions...</div>}

                {monitorError && !selectedMonitorUid && (
                <div className="wm-feedback error" role="alert">{monitorError}</div>
              )}

              {!loadingMonitor &&
                !monitorError &&
                monitorSessions.length === 0 && (
                  <div className="wm-page-state">
                    No website monitoring sessions found.
                  </div>
                )}

              {selectedMonitorSession && (
                <div className="panel website-incidents-panel wm-session-overview">
                  <div className="panel-header">
                    <div>
                      <p className="eyebrow">WEBSITE MONITOR DETAILS</p>
                      <h2>{selectedMonitorSession.name}</h2>
                    </div>
                    <span className={`status-badge ${selectedMonitorSession.status}`}>
                      {selectedMonitorSession.status}
                    </span>
                  </div>

                  <div className="wm-facts-grid">
                    {selectedMonitorSession.task_config.url && <div className="wm-fact wm-url-fact"><span>Monitored URL</span><strong title={selectedMonitorSession.task_config.url}>{selectedMonitorSession.task_config.url}</strong></div>}
                    {selectedMonitorSession.task_config.interval_seconds != null && <div className="wm-fact"><span>Interval</span><strong>{selectedMonitorSession.task_config.interval_seconds} seconds</strong></div>}
                    {selectedMonitorSession.started_at && <div className="wm-fact"><span>Started</span><strong>{formatDateTime(selectedMonitorSession.started_at)}</strong></div>}
                    {selectedMonitorSession.last_activity_at && <div className="wm-fact"><span>Last activity</span><strong>{formatDateTime(selectedMonitorSession.last_activity_at)}</strong></div>}
                    {selectedMonitorSession.completed_at && <div className="wm-fact"><span>Completed</span><strong>{formatDateTime(selectedMonitorSession.completed_at)}</strong></div>}
                    {selectedMonitorSession.created_at && <div className="wm-fact"><span>Created</span><strong>{formatDateTime(selectedMonitorSession.created_at)}</strong></div>}
                  </div>
                  {selectedMonitorSession.result && <div className="wm-latest-result">
                    <div className="wm-result-heading"><span className="process-kicker">LATEST CHECK RESULT</span>{selectedMonitorSession.result.is_available != null && <span className={selectedMonitorSession.result.is_available ? 'wm-check-status available' : 'wm-check-status unavailable'}><i />{selectedMonitorSession.result.is_available ? 'Available' : 'Unavailable'}</span>}</div>
                    <div className="wm-result-facts">
                      {selectedMonitorSession.result.status_code != null && <div><span>HTTP status</span><strong>{selectedMonitorSession.result.status_code}</strong></div>}
                      {selectedMonitorSession.result.response_time_ms != null && <div><span>Response time</span><strong>{selectedMonitorSession.result.response_time_ms} ms</strong></div>}
                      {selectedMonitorSession.result.checked_at && <div><span>Checked at</span><strong>{formatDateTime(selectedMonitorSession.result.checked_at)}</strong></div>}
                    </div>
                    {selectedMonitorSession.result.error_message && <p className="wm-result-error">{selectedMonitorSession.result.error_message}</p>}
                  </div>}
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

                  {loadingMonitorAnalytics && <div className="wm-page-state" role="status"><span className="dashboard-loader" />Loading analytics...</div>}
                  {monitorAnalyticsError && <div className="wm-feedback error" role="alert">{monitorAnalyticsError}</div>}
                  {!loadingMonitorAnalytics && !monitorAnalyticsError && !monitorAnalytics && <div className="wm-page-state">Analytics are not available for this session and period.</div>}
                  {!loadingMonitorAnalytics && !monitorAnalyticsError && monitorAnalytics && (
                    <>
                      {monitorAnalytics.total_checks === 0 && <div className="wm-page-state">No checks were recorded in the selected period.</div>}
                      <div className="metric-grid wm-analytics-grid">
                        <MetricCard title="Total checks" value={String(monitorAnalytics.total_checks)} change="Selected period" icon="C" color="purple" />
                        <MetricCard title="Successful checks" value={String(monitorAnalytics.available_checks)} change="Selected period" icon="OK" color="green" />
                        <MetricCard title="Failed checks" value={String(monitorAnalytics.failed_checks)} change="Selected period" icon="!" color="orange" />
                        {monitorAnalytics.availability_percentage != null && <MetricCard title="Availability" value={monitorAnalytics.availability_percentage.toFixed(2) + '%'} change="Selected period" icon="%" color="blue" />}
                        {monitorAnalytics.average_response_time_ms != null && <MetricCard title="Average response" value={monitorAnalytics.average_response_time_ms.toFixed(0) + ' ms'} change="Successful checks" icon="AVG" color="blue" />}
                        {monitorAnalytics.minimum_response_time_ms != null && <MetricCard title="Minimum response" value={monitorAnalytics.minimum_response_time_ms.toFixed(0) + ' ms'} change="Fastest successful check" icon="MIN" color="green" />}
                        {monitorAnalytics.maximum_response_time_ms != null && <MetricCard title="Maximum response" value={monitorAnalytics.maximum_response_time_ms.toFixed(0) + ' ms'} change="Slowest successful check" icon="MAX" color="orange" />}
                        {monitorAnalytics.total_checks > 0 && <MetricCard title="Estimated downtime" value={(monitorAnalytics.estimated_downtime_seconds / 60).toFixed(1) + ' min'} change="Estimate based on failed checks" icon="!" color="orange" />}
                      </div>
                      <p className="wm-analytics-note">Downtime is estimated from failed checks and the configured monitoring interval; it is not an exact outage duration.</p>
                    </>
                  )}
                </div>
              )}
              {selectedMonitorUid && (
                <div className="panel monitor-session-details wm-incidents-panel">
                  <div className="panel-header">
                    <div>
                      <p className="eyebrow">INCIDENT MANAGEMENT</p>
                      <h2>Website Incidents</h2>
                      <p className="subtitle">
                        Track detected outages, repeated failures, and recovery events.
                      </p>
                    </div>
                  </div>

                  {monitorIncidentError && (
                    <div className="wm-feedback error" role="alert">{monitorIncidentError}</div>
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

                      {(monitorIncidentSummary.latest_detected_at || monitorIncidentSummary.latest_resolved_at) && <div className="wm-incident-latest-facts">
                        {monitorIncidentSummary.latest_detected_at && <div><span>Latest incident detected</span><strong>{formatDateTime(monitorIncidentSummary.latest_detected_at)}</strong></div>}
                        {monitorIncidentSummary.latest_resolved_at && <div><span>Latest recovery detected</span><strong>{formatDateTime(monitorIncidentSummary.latest_resolved_at)}</strong></div>}
                      </div>}
                    </>
                  )}
                  <div className="panel-header">
                    <div><h3>Incident history</h3><p className="wm-incident-row-count">{monitorIncidents.length} incidents returned · maximum 500</p></div>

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
                    <div className="wm-page-state" role="status"><span className="dashboard-loader" />Loading incidents...</div>
                  ) : monitorIncidentError ? null : filteredMonitorIncidents.length === 0 ? (
                      <div className="wm-page-state">
                      {monitorIncidentFilter === 'all'
                        ? 'No incidents recorded for this website.'
                        : `No ${monitorIncidentFilter} incidents found.`}
                      </div>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>AFFECTED URL</th><th>STATUS</th><th>FAILURES</th><th>FIRST OCCURRENCE</th><th>LAST FAILURE</th><th>RESOLVED AT</th>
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
                              <td>{incident.resolved_at ? formatDateTime(incident.resolved_at) : ''}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
              {selectedMonitorUid && (
                <section className="wm-history-panel" aria-labelledby="wm-history-title">
                  <div className="wm-section-heading"><div><span className="process-kicker">CHECK HISTORY</span><h2 id="wm-history-title">Website checks</h2><p>Recent check records returned for the selected monitor session.</p></div>{monitorHistory.length > 0 && <span className="wm-history-count">{monitorHistory.length} rows returned</span>}</div>
                  {loadingMonitor && monitorHistory.length === 0 && <div className="wm-page-state" role="status"><span className="dashboard-loader" />Loading check history...</div>}
                  {monitorError && <div className="wm-feedback error" role="alert">{monitorError}</div>}
                  {!loadingMonitor && !monitorError && monitorHistory.length === 0 && <div className="wm-page-state">No website checks have been recorded for this session yet.</div>}
                  {monitorHistory.length > 0 && (
                    <>
                      {loadingMonitor && <p className="wm-refreshing-note" role="status">Refreshing check history...</p>}
                      <div className="metric-grid wm-history-metrics">
                        <MetricCard title="Checks in history" value={String(totalMonitorChecks)} change="Rows returned by history" icon="C" color="purple" />
                        <MetricCard title="Successful checks" value={String(availableMonitorChecks)} change="Available responses" icon="OK" color="green" />
                        <MetricCard title="Failed checks" value={String(unavailableMonitorChecks)} change="Unavailable responses" icon="!" color="orange" />
                        {averageMonitorResponseTime != null && <MetricCard title="Average response" value={averageMonitorResponseTime.toFixed(0) + ' ms'} change="Checks with response time" icon="AVG" color="blue" />}
                      </div>
                      <div className="table-wrap wm-history-table-wrap">
                        <table>
                          <thead><tr><th>CHECKED URL</th><th>RESULT</th><th>HTTP STATUS</th><th>RESPONSE TIME</th><th>CHECKED AT</th><th>ERROR DETAILS</th></tr></thead>
                          <tbody>
                            {monitorHistory.map((check) => (
                              <tr key={check.id}>
                                <td className="wm-url-cell">{check.url}</td>
                                <td><span className={check.is_available ? 'wm-check-status available' : 'wm-check-status unavailable'}><i />{check.is_available ? 'Available' : 'Unavailable'}</span></td>
                                <td>{check.status_code ?? ''}</td>
                                <td>{check.response_time_ms != null ? check.response_time_ms + ' ms' : ''}</td>
                                <td><time dateTime={check.checked_at}>{formatDateTime(check.checked_at)}</time></td>
                                <td className="wm-error-detail">{check.error_message ?? ''}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                </section>
              )}
            </section>
          )}
        {activeNav === 'Process Monitor' && (
          <section className="panel process-monitor-console">
            <div className="panel-header">
              <div>
                <p className="process-kicker">PROCESS MONITOR</p>
                <h2>Monitoring sessions</h2>
                <p className="subtitle">Review session health, configuration, and process events reported by the selected desktop agent.</p>
              </div>

              <button
                className="primary-button"
                type="button"
                onClick={() => {
                  setProcessMonitorFormOpen((current) => !current)
                  setCreateProcessMonitorError('')
                  setProcessMonitorActionError('')
                  setProcessMonitorActionSuccess('')
                }}
                disabled={creatingProcessMonitor}
              >
                {processMonitorFormOpen ? 'Close form' : '+ Create monitor'}
              </button>
            </div>

          {processMonitorActionError && <div className="pm-feedback error" role="alert">{processMonitorActionError}</div>}
            {processMonitorActionSuccess && <div className="pm-feedback success" role="status">{processMonitorActionSuccess}</div>}

            <div className="pm-agent-context">
              <div className="pm-agent-icon"><Cpu size={17} /></div>
              <div className="pm-agent-name"><span>MONITORED AGENT</span><strong>{selectedProcessMonitorAgent?.name ?? (selectedProcessMonitorSession?.agent_id ? 'Agent unavailable' : 'No agent linked')}</strong><small>{selectedProcessMonitorAgent?.hostname ?? (selectedProcessMonitorSession ? 'Agent details are not available' : 'Choose a process monitoring session')}</small></div>
              <span className={`pm-status-pill ${selectedProcessMonitorSession?.status.toLowerCase() ?? 'unknown'}`}><i />{selectedProcessMonitorSession?.status ?? 'No session selected'}</span>
            </div>

            <div className="pm-session-toolbar">
              <label className="pm-session-select-label" htmlFor="process-monitor-session">MONITOR SESSION</label>
              <select
                id="process-monitor-session"
                aria-label="Select process monitoring session"
                value={selectedProcessMonitorUid}
                disabled={processMonitorActionLoading}
                onChange={(event) => { setSelectedProcessMonitorUid(event.target.value); setProcessMonitorActionError(''); setProcessMonitorActionSuccess(''); setProcessEventPage(0) }}
              >
                <option value="">Select a process monitoring session</option>
                {processMonitorSessions.map((session) => (
                  <option key={session.session_uid} value={session.session_uid}>
                    {session.name} — {session.status}
                  </option>
                ))}
              </select>

              <div className="pm-session-actions">
                {processMonitorCanStart && <button className="primary-button" type="button" onClick={() => handleProcessMonitorAction('start')} disabled={processMonitorActionLoading}>{processMonitorOperation === 'start' ? 'Starting...' : 'Start'}</button>}
                {processMonitorCanPause && <button className="text-button" type="button" onClick={() => handleProcessMonitorAction('pause')} disabled={processMonitorActionLoading}>{processMonitorOperation === 'pause' ? 'Pausing...' : 'Pause'}</button>}
                {processMonitorCanResume && <button className="primary-button" type="button" onClick={() => handleProcessMonitorAction('resume')} disabled={processMonitorActionLoading}>{processMonitorOperation === 'resume' ? 'Resuming...' : 'Resume'}</button>}
                {processMonitorCanStop && <button className="pm-stop-button" type="button" onClick={() => handleProcessMonitorAction('stop')} disabled={processMonitorActionLoading}>{processMonitorOperation === 'stop' ? 'Stopping...' : 'Stop'}</button>}
                {!selectedProcessMonitorSession && <span className="pm-toolbar-hint">Select a session to view its controls.</span>}
              </div>
            </div>
            {processMonitorFormOpen && (
              <form
                className="monitor-create-form"
                onSubmit={(event) => {
                  event.preventDefault()
                  handleCreateProcessMonitor()
                }}
              >
                <div className="pm-form-heading"><span className="process-kicker">NEW SESSION</span><h3>Create process monitor</h3><p>Choose the agent, sampling interval, and process changes to track.</p></div>
                <div className="pm-form-grid">
                <label>
                  <span>Session name</span>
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
                  <span>Desktop agent</span>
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
                  <span>Monitoring interval</span>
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
                  <small>Choose an interval from 5 to 3600 seconds.</small>
                </label>
                </div>

                <fieldset className="pm-config-fieldset"><legend>Tracking options</legend><p>Choose which process changes are recorded by this monitor.</p><div className="pm-config-grid">
                  <label className="pm-config-option"><input type="checkbox" checked={monitorCpu} onChange={(event) => setMonitorCpu(event.target.checked)} /><span><strong>CPU changes</strong><small>Record process CPU changes.</small></span></label>
                  <label className="pm-config-option"><input type="checkbox" checked={monitorMemory} onChange={(event) => setMonitorMemory(event.target.checked)} /><span><strong>Memory changes</strong><small>Record process memory changes.</small></span></label>
                  <label className="pm-config-option"><input type="checkbox" checked={monitorHealth} onChange={(event) => setMonitorHealth(event.target.checked)} /><span><strong>Process health</strong><small>Track reported process health.</small></span></label>
                  <label className="pm-config-option"><input type="checkbox" checked={trackNewProcesses} onChange={(event) => setTrackNewProcesses(event.target.checked)} /><span><strong>New processes</strong><small>Track newly started processes.</small></span></label>
                  <label className="pm-config-option"><input type="checkbox" checked={trackTerminatedProcesses} onChange={(event) => setTrackTerminatedProcesses(event.target.checked)} /><span><strong>Terminated processes</strong><small>Track processes that exit.</small></span></label>
                </div></fieldset>

                {createProcessMonitorError && <div className="pm-feedback error" role="alert">{createProcessMonitorError}</div>}

                <div className="page-heading-actions">
                  <button
                    className="primary-button"
                    type="submit"
                    disabled={creatingProcessMonitor || agents.length === 0}
                  >
                    {creatingProcessMonitor ? 'Creating...' : 'Create monitor'}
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
            <div className="pm-page-state" role="status"><span className="dashboard-loader" />Loading process monitor data...</div>
          )}

          {processMonitorError && !selectedProcessMonitorSession && (
            <div className="pm-feedback error" role="alert">{processMonitorError}</div>
          )}

          {!loadingProcessMonitor &&
            !processMonitorError &&
            processMonitorSessions.length === 0 && (
              <div className="pm-page-state">No process monitoring sessions found. Create a monitor to get started.</div>
            )}

          {processMonitorSessions.find(
            (session) => session.session_uid === selectedProcessMonitorUid,
          ) && (
            <>
              <div className="metric-grid">
                <MetricCard
                  title="Events on page"
                  value={String(processMonitorEvents.length)}
                  change={`Page ${processEventPage + 1} · ${PROCESS_EVENTS_PER_PAGE} per page`}
                  icon="◉"
                  color="purple"
                />

                <MetricCard
                  title="Monitoring Interval"
                  value={selectedProcessMonitorSession?.task_config.interval_seconds != null ? `${selectedProcessMonitorSession.task_config.interval_seconds} sec` : '—'}
                  change="Configured between snapshots"
                  icon="◷"
                  color="blue"
                />

                <MetricCard
                  title="Agent"
                  value={
                    selectedProcessMonitorAgent?.name ?? '—'
                  }
                  change={selectedProcessMonitorAgent?.hostname ?? 'Agent details unavailable'}
                  icon="⌘"
                  color="green"
                />

                <MetricCard
                  title="Session Status"
                  value={
                    selectedProcessMonitorSession?.status ?? '—'
                  }
                  change="Current state"
                  icon="◎"
                  color="orange"
                />
              </div>

              <section className="pm-tracking-summary" aria-label="Session tracking configuration">
                <div><span className="process-kicker">TRACKING CONFIGURATION</span><p>Settings reported by this session.</p></div>
                {processMonitorTrackingOptions.length > 0 ? processMonitorTrackingOptions.map(([label, enabled]) => <div className={`pm-tracking-chip ${enabled === undefined ? 'not-reported' : enabled ? 'enabled' : 'disabled'}`} key={label}><span>{label}</span><strong>{enabled === undefined ? 'Not reported' : enabled ? 'On' : 'Off'}</strong></div>) : <span className="pm-tracking-empty">Select a session to view its tracking options.</span>}
              </section>

              <div className="panel monitor-session-details pm-events-panel">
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
                    disabled={!selectedProcessMonitorUid || processMonitorActionLoading}
                  >
                    {processMonitorOperation === 'export' ? 'Exporting...' : 'Export CSV'}
                  </button>
                </div>
                <div className="process-event-filters pm-event-filters" role="group" aria-label="Filter process events">
                  <button
                    type="button"
                    aria-pressed={processEventFilter === 'all'}
                    className={processEventFilter === 'all' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('all')}
                  >
                    All Events ({processMonitorEvents.length} on page)
                  </button>

                  <button
                    type="button"
                    aria-pressed={processEventFilter === 'process_started'}
                    className={processEventFilter === 'process_started' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_started')}
                  >
                    Started ({processMonitorEvents.filter(e => e.event_type === 'process_started').length})
                  </button>

                  <button
                    type="button"
                    aria-pressed={processEventFilter === 'process_terminated'}
                    className={processEventFilter === 'process_terminated' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_terminated')}
                  >
                    Terminated ({processMonitorEvents.filter(e => e.event_type === 'process_terminated').length})
                  </button>

                  <button
                    type="button"
                    aria-pressed={processEventFilter === 'process_changed'}
                    className={processEventFilter === 'process_changed' ? 'active' : ''}
                    onClick={() => setProcessEventFilter('process_changed')}
                  >
                    Changed ({processMonitorEvents.filter(e => e.event_type === 'process_changed').length})
                  </button>
                </div>

                <div className="pm-events-meta"><span>{filteredProcessMonitorEvents.length} events on this page</span><span>Page {processEventPage + 1} · {PROCESS_EVENTS_PER_PAGE} per page</span></div>

                {loadingProcessMonitor && processMonitorEvents.length === 0 ? (
                  <div className="pm-event-state" role="status"><span className="dashboard-loader" />Loading process events...</div>
                ) : processMonitorError ? (
                  <div className="pm-event-state error" role="alert">{processMonitorError}</div>
                ) : processMonitorEvents.length === 0 ? (
                  <div className="pm-event-state">No process events are available on this page yet.</div>
                ) : filteredProcessMonitorEvents.length === 0 ? (
                  <div className="pm-event-state">No events match this filter on the current page.</div>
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
                        {filteredProcessMonitorEvents.map((event) => (
                          <tr key={event.id}>
                            <td>
                              <span className={`status-badge ${event.event_type}`}>
                                {event.event_type.replaceAll('_', ' ')}
                              </span>
                            </td>
                            <td><div className="pm-event-process"><strong>{event.process_name}</strong><small>{event.process_create_time != null ? `Started ${new Date(event.process_create_time * 1000).toLocaleString()}` : 'Start time unavailable'}</small></div></td>
                            <td>{event.pid}</td>
                            <td><time dateTime={event.recorded_at}>{formatDateTime(event.recorded_at)}</time></td>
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

                <div className="process-event-pagination">
                  <span>
                    Showing {processMonitorEvents.length === 0 ? 0 : processEventPage * PROCESS_EVENTS_PER_PAGE + 1} to {processEventPage * PROCESS_EVENTS_PER_PAGE + processMonitorEvents.length} events · Page {processEventPage + 1}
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
          <ActivityLogsPage
            agent={selectedAgent}
            activities={activities.filter((activity) => activity.agent_id === selectedAgentId)}
            loading={loadingActivity}
            error={activityError}
            onRefresh={() => setRefreshKey((current) => current + 1)}
          />
        )}
        {activeNav === 'AI Assistant' && (
          <AssistantPage
            messages={aiMessages}
            input={aiInput}
            loading={aiLoading}
            error={aiError}
            failedMessage={aiFailedMessage}
            canRetry={aiCanRetry}
            serviceState={aiServiceState}
            model={aiResponseModel}
            onInputChange={setAiInput}
            onSend={(message, isRetry) => { void handleSendAIMessage(message, isRetry) }}
            onRetry={() => { void handleSendAIMessage(aiFailedMessage, true) }}
          />
        )}
        {activeNav !== 'Website Monitor' &&
          activeNav !== 'Activity Logs' &&
          activeNav !== 'AI Assistant' &&
          activeNav !== 'Teams' &&
          activeNav !== 'Approvals' &&
          activeNav !== 'Notifications' &&
          activeNav !== 'Capability Registry' &&
          activeNav !== 'Profile' &&
          activeNav !== 'Settings' && (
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
            <DashboardPage
              agent={selectedAgent ?? null}
              overview={dashboard?.agent.id === selectedAgentId ? dashboard : null}
              metricsHistory={metricsHistory}
              activities={activities}
              loadingDashboard={loadingDashboard}
              loadingMetricsHistory={loadingMetricsHistory}
              metricsHistoryError={metricsHistoryError}
              loadingActivity={loadingActivity}
              activityError={activityError}
              healthyCount={healthyCount}
              warningCount={warningCount}
              criticalCount={criticalCount}
              onRefresh={() => setRefreshKey((current) => current + 1)}
              onViewProcesses={() => setActiveNav('Processes')}
              onViewActivity={() => setActiveNav('Activity Logs')}
              onOpenProcess={(process) => {
                setSelectedProcess(process)
                setActiveNav('Processes')
              }}
            />
          )}
          {activeNav === 'Processes' && (
          <section className="processes-page">
            <div className="process-agent-context">
              <div className="process-agent-mark"><Cpu size={18} /></div>
              <div><span className="process-kicker">SELECTED AGENT</span><strong>{selectedAgent?.name ?? 'No agent selected'}</strong><small>{selectedAgent?.hostname ?? 'Choose an agent to view its process snapshot'}</small></div>
              <div className={`process-agent-status ${selectedAgent?.status.toLowerCase() === 'online' ? 'is-online' : selectedAgent?.status.toLowerCase() === 'offline' ? 'is-offline' : ''}`}><span />{selectedAgent?.status ?? 'Unavailable'}</div>
              <div className="process-total"><span>Processes in snapshot</span><strong>{dashboard ? dashboard.process_count : '—'}</strong></div>
            </div>
            <section className="panel process-table-panel">
              <div className="panel-header">
                <div><h2>Running processes</h2><p>Latest process snapshot from the selected desktop agent</p></div>
                <span className="process-result-count">{filteredProcesses.length} shown</span>
              </div>
              {dashboard?.process_snapshot_complete === false && (
                <p className="process-snapshot-warning" role="status">
                  Partial process snapshot: up to 2,000 processes are reported,
                  prioritized by CPU use and memory. Some processes may be inaccessible.
                </p>
              )}
              <div className="process-toolbar">
                <label className="process-search"><Search size={15} aria-hidden="true" /><input aria-label="Search processes by name or PID" placeholder="Search name or PID" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
                <select aria-label="Filter processes by health" value={filter} onChange={(event) => setFilter(event.target.value)}>
                  <option value="All">All health</option><option value="Healthy">Healthy</option><option value="Warning">Warning</option><option value="Critical">Critical</option>
                </select>
              </div>
              {loadingDashboard ? <div className="process-state" role="status">Loading process snapshot…</div> : dashboardError ? <div className="process-state process-state-error" role="alert">{dashboardError}</div> : !dashboard ? <div className="process-state">Select an agent to view its process snapshot.</div> : processes.length === 0 ? <div className="process-state">No processes were reported in the latest snapshot.</div> : filteredProcesses.length === 0 ? <div className="process-state">No processes match this search and health filter.</div> : (
              <div className="table-wrap process-table-wrap"><table className="processes-table">
                <thead><tr>
                  {([['name', 'PROCESS'], ['pid', 'PID'], ['cpu_percent', 'CPU'], ['memory_rss', 'MEMORY']] as const).map(([key, label]) => <th key={key} aria-sort={processSort.key === key ? (processSort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}><button type="button" className="sort-header" onClick={() => toggleProcessSort(key)}>{label}{processSort.key === key ? (processSort.direction === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />) : <span className="sort-placeholder">↕</span>}</button></th>)}
                  <th>STATUS</th><th>HEALTH</th>
                </tr></thead>
                <tbody>{filteredProcesses.map((process) => {
                  const health = normalizeHealth(process.health_status)
                  const healthLabel = health === 'unknown' ? 'Unknown' : health.charAt(0).toUpperCase() + health.slice(1)
                  return <tr key={`${process.pid}-${process.name}`} className={`clickable-process-row${selectedProcess?.pid === process.pid ? ' is-selected' : ''}`} onClick={() => { setSelectedProcess(process); setStopProcessState(null) }}>
                    <td><div className="process-name"><span className="process-symbol"><Cpu size={14} /></span><div><strong>{process.name}</strong><small>{process.health_reasons[0] || 'Process snapshot detail'}</small></div></div></td>
                    <td className="process-number">{process.pid}</td><td>{process.cpu_percent.toFixed(1)}%</td><td><span className="memory-value"><MemoryStick size={13} />{(process.memory_rss / 1024 ** 2).toFixed(1)} MB</span></td><td><span className={`process-status status-${process.status.toLowerCase()}`}>{process.status || 'Unknown'}</span></td><td><HealthBadge status={healthLabel} /></td>
                  </tr>
                })}</tbody>
              </table></div>
              )}
              {selectedProcess && <div className="process-details">
                <div className="process-detail-heading"><div><span className="process-kicker">PROCESS DETAILS</span><h3>{selectedProcess.name}</h3><small>PID {selectedProcess.pid}</small></div><button className="text-button" type="button" onClick={() => { setSelectedProcess(null); setStopProcessState(null) }}>Close</button></div>
                <div className="process-details-grid"><div><span>CPU usage</span><strong>{selectedProcess.cpu_percent.toFixed(1)}%</strong></div><div><span>Memory usage</span><strong>{(selectedProcess.memory_rss / 1024 ** 2).toFixed(1)} MB</strong></div><div><span>Status</span><strong>{selectedProcess.status || 'Unknown'}</strong></div><div><span>Health</span><strong>{selectedProcess.health_status || 'Unknown'}</strong></div><div><span>Started</span><strong>{selectedProcess.create_time ? new Date(selectedProcess.create_time * 1000).toLocaleString() : 'Unknown'}</strong></div></div>
                <div className="process-health-reasons"><strong>Health details</strong><p>{selectedProcess.health_reasons.length > 0 ? selectedProcess.health_reasons.join(' · ') : 'No health issues reported.'}</p></div>
                {stopProcessState && <div className={`stop-feedback ${stopProcessState.status}`} role={stopProcessState.status === 'failed' ? 'alert' : 'status'}>{stopProcessState.status === 'processing' && <span className="stop-spinner" aria-hidden="true" />}{stopProcessState.message}</div>}
                <div className="process-actions"><button className="stop-process-button" type="button" onClick={handleStopProcess} disabled={stopProcessState?.status === 'processing' || selectedProcess.create_time === null}>{stopProcessState?.status === 'processing' ? 'Stopping process…' : 'Stop process'}</button></div>
              </div>}
            </section>
            <div className="health-summary-strip"><span>Process health</span><div className="health-count healthy"><HealthBadge status="Healthy" /> <strong>{healthyCount}</strong></div><div className="health-count warning"><HealthBadge status="Warning" /> <strong>{warningCount}</strong></div><div className="health-count critical"><HealthBadge status="Critical" /> <strong>{criticalCount}</strong></div></div>
          </section>
          )}

          {activeNav === 'Health Monitor' && (
            <section className="health-monitor-page">
              <div className="process-agent-context health-agent-context">
                <div className="process-agent-mark"><Cpu size={18} /></div>
                <div><span className="process-kicker">SYSTEM HEALTH · SELECTED AGENT</span><strong>{selectedAgent?.name ?? 'No agent selected'}</strong><small>{selectedAgent?.hostname ?? 'Choose an agent to view health'}</small></div>
                <div className={`process-agent-status ${selectedAgent?.status.toLowerCase() === 'online' ? 'is-online' : selectedAgent?.status.toLowerCase() === 'offline' ? 'is-offline' : ''}`}><span />{selectedAgent?.status ?? 'Unavailable'}</div>
              </div>
              <div className="metric-grid">
                <MetricCard
                  title="Healthy Processes"
                  value={dashboard ? String(healthyCount) : '—'}
                  change="Running normally"
                  icon="✓"
                  color="green"
                />

                <MetricCard
                  title="Warning Processes"
                  value={dashboard ? String(warningCount) : '—'}
                  change="Need attention"
                  icon="△"
                  color="orange"
                />

                <MetricCard
                  title="Critical Processes"
                  value={dashboard ? String(criticalCount) : '—'}
                  change="Unhealthy processes"
                  icon="!"
                  color="red"
                />

                <MetricCard
                  title="Total Processes"
                  value={dashboard ? String(processes.length) : '—'}
                  change="Latest process snapshot"
                  icon="▤"
                  color="blue"
                />
              </div>

              <section className="panel health-details-panel">
                <div className="panel-header">
                  <div>
                    <span className="process-kicker">LATEST SNAPSHOT</span>
                    <h2>Process health details</h2>
                    <p>
                      Health status and reasons reported by your desktop agent
                    </p>
                  </div>
                </div>

                {loadingDashboard ? (
                  <div className="process-state" role="status">Loading process health…</div>
                ) : dashboardError ? (
                  <div className="process-state process-state-error" role="alert">{dashboardError}</div>
                ) : !dashboard ? (
                  <div className="process-state">Select an agent to view health details.</div>
                ) : processes.length === 0 ? (
                  <div className="process-state">No processes were reported in the latest snapshot.</div>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>PROCESS</th><th>PID</th><th>CPU</th><th>MEMORY</th><th>STATUS</th><th>HEALTH</th><th>HEALTH DETAILS</th>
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
                              <td><strong>{process.name}</strong></td><td className="process-number">{process.pid}</td>
                              <td>
                                {process.cpu_percent.toFixed(1)}%
                              </td>
                              <td>
                                {(
                                  process.memory_rss /
                                  1024 ** 2
                                ).toFixed(1)} MB
                              </td>
                              <td><span className={`process-status status-${process.status.toLowerCase()}`}>{process.status || 'Unknown'}</span></td><td><HealthBadge status={healthLabel} /></td>
                              <td className="health-detail-cell">{details}</td>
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
            <ReportsPage
              agent={selectedAgent}
              metricsHistory={metricsHistory}
              activities={activities}
              alertCount={dashboard?.agent.id === selectedAgentId ? alertCount : null}
              loadingMetrics={loadingMetricsHistory}
              metricsError={metricsHistoryError}
              loadingActivity={loadingActivity}
              activityError={activityError}
            />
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
    </AppShell>
  )
}

export default App
