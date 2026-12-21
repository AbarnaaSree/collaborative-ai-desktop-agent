export interface Agent {
  id: number
  agent_uid: string
  name: string
  hostname: string
  operating_system?: string | null
  agent_version?: string | null
  status: string
  last_heartbeat: string | null
}

export interface DashboardProcess {
  pid: number
  name: string
  status: string
  cpu_percent: number
  memory_rss: number
  create_time: number | null
  health_status: string
  health_reasons: string[]
}

export interface DashboardOverview {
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
  process_snapshot_complete: boolean | null
}

export interface ActivityLog {
  id: number
  agent_id: number
  event_type: string
  message: string
  created_at: string
}

export interface ResourceMetric {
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
