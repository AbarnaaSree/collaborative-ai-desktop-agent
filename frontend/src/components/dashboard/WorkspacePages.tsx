import { useEffect, useState } from 'react'
import { Bell, Check, CheckCheck, CircleAlert, Clock3, Layers3, Plus, RefreshCw, Search, ShieldCheck, Users, X } from 'lucide-react'
import { apiDeleteRequest, apiPatchRequest, apiPostRequest, apiRequest } from '../../api'
import type { Agent } from './types'

interface CurrentUser { id: number; email: string; full_name: string; is_active: boolean }
interface TeamMember { user_id: number; email: string; full_name: string; role: 'owner' | 'admin' | 'controller' | 'viewer' | 'member' }
interface Team { id: number; name: string; description: string | null; created_by: number; members: TeamMember[] }
interface Approval {
  approval_uid: string
  requested_by_user_id: number
  team_id: number | null
  agent_id: number | null
  session_id: number | null
  action_type: string
  action_payload: Record<string, unknown>
  reason: string | null
  risk_level: string
  status: string
  approver_user_id: number | null
  decision_reason: string | null
  decision_at: string | null
  command_id: number | null
  expires_at: string | null
  created_at: string
}
interface ApprovalRow extends Approval { can_decide: boolean }
interface NotificationRecord {
  id: number
  user_id: number
  agent_id: number | null
  event_type: string
  title: string
  message: string
  is_read: boolean
  created_at: string
  read_at: string | null
}
interface UnreadCount { unread_count: number }
interface MarkAllResult { updated_count: number }
interface CapabilityDefinition {
  id: number
  capability_key: string
  name: string
  description: string
  category: string
  requires_desktop_agent: boolean
  is_active: boolean
}
interface CapabilityType {
  agent_type: string
  name: string
  description: string
  capabilities: string[]
  requires_desktop_agent: boolean
}
interface AssignedCapability {
  capability_id: number
  capability_key: string
  name: string
  description: string
  category: string
  version: string | null
  is_enabled: boolean
  last_reported_at: string
}
interface AgentCapabilityResponse { agent_id: number; agent_uid: string; capabilities: AssignedCapability[] }

function dateTime(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function errorText(reason: unknown) {
  if (!(reason instanceof Error)) return 'The request could not be completed.'
  const status = (reason as Error & { status?: number }).status
  if (status === 403) return `Access denied: ${reason.message}`
  if (status === 404) return `The requested record is unavailable: ${reason.message}`
  return reason.message
}

function displayStatus(request: Approval) {
  if (request.status === 'pending' && request.expires_at) {
    const expiresAt = new Date(request.expires_at).getTime()
    if (!Number.isNaN(expiresAt) && expiresAt <= Date.now()) return 'expired'
  }
  return request.status
}

function PageState({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: 'neutral' | 'error' }) {
  return <div className={`workspace-state${tone === 'error' ? ' is-error' : ''}`} role={tone === 'error' ? 'alert' : 'status'}>{children}</div>
}

function RoleBadge({ role }: { role: string }) {
  const tone = role === 'owner' ? 'owner' : role === 'admin' ? 'admin' : role === 'controller' || role === 'member' ? 'control' : 'view'
  return <span className={`workspace-badge role-${tone}`}>{role}</span>
}

function StatusBadge({ status }: { status: string }) {
  const tone = ['approved', 'read', 'enabled'].includes(status.toLowerCase()) ? 'good'
    : ['pending', 'unread'].includes(status.toLowerCase()) ? 'pending'
      : ['rejected', 'expired', 'disabled'].includes(status.toLowerCase()) ? 'bad' : 'neutral'
  return <span className={`workspace-badge status-${tone}`}><i />{status.replaceAll('_', ' ')}</span>
}

function PageHeader({ eyebrow, title, description, onRefresh, refreshing }: { eyebrow: string; title: string; description: string; onRefresh: () => void; refreshing: boolean }) {
  return <div className="workspace-page-heading"><div><p className="process-kicker">{eyebrow}</p><h2>{title}</h2><p>{description}</p></div><button className="text-button" type="button" onClick={onRefresh} disabled={refreshing}><RefreshCw size={14} />{refreshing ? 'Refreshing…' : 'Refresh'}</button></div>
}

export function TeamsPage({ token, refreshKey }: { token: string; refreshKey: number }) {
  const [localRefresh, setLocalRefresh] = useState(0)
  const [teams, setTeams] = useState<Team[]>([])
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [teamName, setTeamName] = useState('')
  const [teamDescription, setTeamDescription] = useState('')
  const [memberUserId, setMemberUserId] = useState('')
  const [memberRole, setMemberRole] = useState<'admin' | 'controller' | 'viewer' | 'member'>('controller')
  const [roleDrafts, setRoleDrafts] = useState<Record<number, TeamMember['role']>>({})

  useEffect(() => {
    let cancelled = false
    async function load() {
      setLoading(true); setError('')
      try {
        const [teamList, user] = await Promise.all([
          apiRequest<Team[]>('/teams', token),
          apiRequest<CurrentUser>('/auth/me', token),
        ])
        if (!cancelled) {
          setTeams(teamList); setCurrentUser(user)
          setSelectedId((current) => teamList.some((team) => team.id === current) ? current : teamList[0]?.id ?? null)
        }
      } catch (reason) { if (!cancelled) setError(errorText(reason)) }
      finally { if (!cancelled) setLoading(false) }
    }
    void load()
    return () => { cancelled = true }
  }, [token, refreshKey, localRefresh])

  const selectedTeam = teams.find((team) => team.id === selectedId)
  const myMembership = selectedTeam?.members.find((member) => member.user_id === currentUser?.id)
  const canManageMembers = myMembership?.role === 'owner' || myMembership?.role === 'admin'
  const canManageRoles = myMembership?.role === 'owner'
  const ownerId = selectedTeam?.members.find((member) => member.role === 'owner')?.user_id

  async function createTeam(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !teamName.trim()) return
    setBusy(true); setError(''); setSuccess('')
    try {
      const created = await apiPostRequest<Team>('/teams', token, { name: teamName.trim(), description: teamDescription.trim() || null })
      setTeams((current) => [created, ...current])
      setSelectedId(created.id); setTeamName(''); setTeamDescription('')
      setSuccess(`Team “${created.name}” created.`)
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusy(false) }
  }

  async function addMember(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const userId = Number(memberUserId)
    if (!selectedTeam || !canManageMembers || busy || !Number.isInteger(userId) || userId <= 0) return
    if (myMembership?.role === 'admin' && memberRole === 'admin') { setError('Admins cannot add other admins.'); return }
    setBusy(true); setError(''); setSuccess('')
    try {
      await apiPostRequest<{ team_id: number; user_id: number; role: string }>(`/teams/${selectedTeam.id}/members`, token, { user_id: userId, role: memberRole })
      const refreshed = await apiRequest<Team[]>('/teams', token)
      setTeams(refreshed); setMemberUserId('')
      setSuccess('Team member added.')
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusy(false) }
  }

  async function saveRole(member: TeamMember) {
    if (!selectedTeam || !canManageRoles || member.role === 'owner' || busy) return
    const role = roleDrafts[member.user_id] ?? member.role
    if (role === member.role) return
    if (!window.confirm(`Change ${member.full_name}'s role from ${member.role} to ${role} in ${selectedTeam.name}?`)) return
    setBusy(true); setError(''); setSuccess('')
    try {
      await apiPatchRequest<{ team_id: number; user_id: number; role: TeamMember['role'] }>(`/teams/${selectedTeam.id}/members/${member.user_id}`, token, { role })
      setTeams((current) => current.map((team) => team.id !== selectedTeam.id ? team : { ...team, members: team.members.map((item) => item.user_id === member.user_id ? { ...item, role } : item) }))
      setSuccess(`Role updated for ${member.full_name}.`)
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusy(false) }
  }

  async function removeMember(member: TeamMember) {
    if (!selectedTeam || !canManageMembers || member.role === 'owner' || (myMembership?.role === 'admin' && member.role === 'admin') || busy) return
    if (!window.confirm(`Remove ${member.full_name} from ${selectedTeam.name}?`)) return
    setBusy(true); setError(''); setSuccess('')
    try {
      await apiDeleteRequest<{ message: string }>(`/teams/${selectedTeam.id}/members/${member.user_id}`, token)
      setTeams((current) => current.map((team) => team.id !== selectedTeam.id ? team : { ...team, members: team.members.filter((item) => item.user_id !== member.user_id) }))
      setSuccess(`${member.full_name} was removed from the team.`)
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusy(false) }
  }

  return <section className="workspace-page">
    <PageHeader eyebrow="WORKSPACE ACCESS" title="Teams" description="Manage team membership and review the roles that govern shared workspace access." onRefresh={() => setLocalRefresh((value) => value + 1)} refreshing={loading} />
    {error && <PageState tone="error">{error}</PageState>}{success && <PageState>{success}</PageState>}
    <div className="workspace-metrics"><article><span>Teams</span><strong>{loading ? '—' : teams.length}</strong><small>Teams you belong to</small></article><article><span>Members</span><strong>{loading || !selectedTeam ? '—' : selectedTeam.members.length}</strong><small>{selectedTeam ? `In ${selectedTeam.name}` : 'Select a team'}</small></article><article><span>Your role</span><strong className="workspace-metric-role">{myMembership?.role ?? '—'}</strong><small>{selectedTeam ? 'Permissions for the selected team' : 'No selected team'}</small></article></div>
    <div className="workspace-two-column">
      <section className="workspace-panel"><div className="workspace-panel-heading"><div><h3>Your teams</h3><p>Team details and member access are returned by the teams API.</p></div></div>
        {loading ? <PageState>Loading teams…</PageState> : teams.length === 0 ? <PageState>You are not a member of any teams yet.</PageState> : <div className="workspace-team-list">{teams.map((team) => <button key={team.id} type="button" className={`workspace-team-option${team.id === selectedId ? ' is-selected' : ''}`} onClick={() => setSelectedId(team.id)}><span className="workspace-team-icon"><Users size={16} /></span><span><strong>{team.name}</strong><small>{team.description || 'No description provided'}</small></span><span className="workspace-team-count">{team.members.length} members</span></button>)}</div>}
      </section>
      <section className="workspace-panel"><div className="workspace-panel-heading"><div><h3>Create a team</h3><p>The creator is assigned the owner role by the backend.</p></div><Plus size={16} /></div><form className="workspace-form" onSubmit={createTeam}><label>Team name<input required maxLength={150} value={teamName} onChange={(event) => setTeamName(event.target.value)} placeholder="e.g. Operations" /></label><label>Description <span className="workspace-optional">Optional</span><textarea value={teamDescription} onChange={(event) => setTeamDescription(event.target.value)} rows={3} placeholder="What this team manages" /></label><button className="primary-button" type="submit" disabled={busy || !teamName.trim()}>{busy ? 'Saving…' : 'Create team'}</button></form></section>
    </div>
    {selectedTeam && <section className="workspace-panel"><div className="workspace-panel-heading"><div><p className="process-kicker">TEAM #{selectedTeam.id}</p><h3>{selectedTeam.name} · members</h3><p>{selectedTeam.description || 'No team description.'} {ownerId ? `Owner user ID ${ownerId}.` : ''}</p></div>{myMembership && <RoleBadge role={myMembership.role} />}</div>
      {canManageMembers ? <form className="workspace-add-member" onSubmit={addMember}><label>Member user ID<input inputMode="numeric" pattern="[0-9]*" required value={memberUserId} onChange={(event) => setMemberUserId(event.target.value)} placeholder="Enter an existing user ID" /></label><label>Role<select value={myMembership?.role !== 'owner' && memberRole === 'admin' ? 'controller' : memberRole} onChange={(event) => setMemberRole(event.target.value as typeof memberRole)}><option value="controller">Controller</option><option value="viewer">Viewer</option><option value="member">Member (legacy)</option>{myMembership?.role === 'owner' && <option value="admin">Admin</option>}</select></label><button className="primary-button" type="submit" disabled={busy || !memberUserId}>{busy ? 'Adding…' : 'Add member'}</button></form> : <p className="workspace-permission-note"><ShieldCheck size={14} />You can view membership. Only team owners and admins can manage it.</p>}
      <div className="workspace-table-wrap"><table className="workspace-table"><thead><tr><th>Member</th><th>User ID</th><th>Role</th><th>Permissions</th><th>Actions</th></tr></thead><tbody>{selectedTeam.members.map((member) => {
        const draft = roleDrafts[member.user_id] ?? member.role
        const isOwner = member.role === 'owner'
        const adminRestricted = myMembership?.role === 'admin' && member.role === 'admin'
        const canEdit = canManageRoles && !isOwner
        return <tr key={member.user_id}><td><strong>{member.full_name}</strong><small>{member.email}{member.user_id === currentUser?.id ? ' · You' : ''}</small></td><td>{member.user_id}</td><td>{canEdit ? <select aria-label={`Role for ${member.full_name}`} value={draft} disabled={busy} onChange={(event) => setRoleDrafts((current) => ({ ...current, [member.user_id]: event.target.value as TeamMember['role'] }))}><option value="admin">Admin</option><option value="controller">Controller</option><option value="viewer">Viewer</option><option value="member">Member</option></select> : <RoleBadge role={member.role} />}</td><td className="workspace-permission-summary">{member.role === 'owner' ? 'Full team management' : member.role === 'admin' ? 'Manage team members' : member.role === 'viewer' ? 'View team resources' : 'Control team resources'}</td><td><div className="workspace-row-actions">{canEdit && draft !== member.role && <button type="button" className="workspace-small-action" disabled={busy} onClick={() => void saveRole(member)}>Save role</button>}<button type="button" className="workspace-icon-action is-danger" aria-label={`Remove ${member.full_name}`} title={isOwner ? 'The owner cannot be removed' : adminRestricted ? 'Admins cannot remove other admins' : !canManageMembers ? 'Insufficient permissions' : 'Remove member'} disabled={!canManageMembers || isOwner || adminRestricted || busy} onClick={() => void removeMember(member)}><X size={14} /></button></div></td></tr>
      })}</tbody></table></div>
    </section>}
  </section>
}

export function ApprovalsPage({ token, agents, refreshKey }: { token: string; agents: Agent[]; refreshKey: number }) {
  const [localRefresh, setLocalRefresh] = useState(0)
  const [requests, setRequests] = useState<ApprovalRow[]>([])
  const [loading, setLoading] = useState(false)
  const [busyUid, setBusyUid] = useState('')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [filter, setFilter] = useState('all')

  useEffect(() => {
    let cancelled = false
    async function load() {
      setLoading(true); setError('')
      const [inboxResult, mineResult] = await Promise.allSettled([
        apiRequest<Approval[]>('/approvals/inbox', token),
        apiRequest<Approval[]>('/approvals/mine', token),
      ])
      if (!cancelled) {
        const errors: string[] = []
        const inbox = inboxResult.status === 'fulfilled' ? inboxResult.value : (errors.push(`Approver inbox: ${errorText(inboxResult.reason)}`), [])
        const mine = mineResult.status === 'fulfilled' ? mineResult.value : (errors.push(`Submitted requests: ${errorText(mineResult.reason)}`), [])
        const merged = new Map<string, ApprovalRow>()
        for (const request of mine) merged.set(request.approval_uid, { ...request, can_decide: false })
        for (const request of inbox) merged.set(request.approval_uid, { ...request, can_decide: true })
        setRequests([...merged.values()].sort((left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime()))
        if (errors.length) setError(errors.join(' · '))
      }
      if (!cancelled) setLoading(false)
    }
    void load()
    return () => { cancelled = true }
  }, [token, refreshKey, localRefresh])

  async function decide(request: ApprovalRow, decision: 'approve' | 'reject') {
    if (!request.can_decide || displayStatus(request) !== 'pending' || busyUid) return
    const action = decision === 'approve' ? 'approve this request and queue its command' : 'reject this request'
    if (!window.confirm(`Are you sure you want to ${action}? The backend will re-check your authority and the request status.`)) return
    setBusyUid(request.approval_uid); setError(''); setSuccess('')
    try {
      const updated = await apiPostRequest<Approval>(`/approvals/${request.approval_uid}/${decision}`, token, { decision_reason: null })
      setRequests((current) => current.map((item) => item.approval_uid === updated.approval_uid ? { ...updated, can_decide: false } : item))
      setSuccess(decision === 'approve' ? 'Approval recorded. The requested command was queued by the backend.' : 'Request rejected.')
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusyUid('') }
  }

  const inboxPending = requests.filter((request) => request.can_decide && displayStatus(request) === 'pending').length
  const filtered = requests.filter((request) => filter === 'all' || displayStatus(request) === filter)
  const agentById = new Map(agents.map((agent) => [agent.id, agent]))

  return <section className="workspace-page">
    <PageHeader eyebrow="GOVERNED OPERATIONS" title="Approvals" description="Review requests you submitted and pending requests the backend has authorized you to decide." onRefresh={() => setLocalRefresh((value) => value + 1)} refreshing={loading} />
    {error && <PageState tone="error">{error}</PageState>}{success && <PageState>{success}</PageState>}
    <div className="workspace-metrics"><article><span>Requests loaded</span><strong>{loading ? '—' : requests.length}</strong><small>Own requests and authorized inbox</small></article><article><span>Pending for you</span><strong>{loading ? '—' : inboxPending}</strong><small>Returned by the approver inbox</small></article><article><span>Approved</span><strong>{loading ? '—' : requests.filter((item) => item.status === 'approved').length}</strong><small>In loaded requests</small></article></div>
    <section className="workspace-panel"><div className="workspace-panel-heading"><div><h3>Approval requests</h3><p>Only requests returned by the authorized inbox show decision controls.</p></div><div className="workspace-filter"><label htmlFor="approval-filter">Status</label><select id="approval-filter" value={filter} onChange={(event) => setFilter(event.target.value)}><option value="all">All loaded</option><option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="expired">Expired</option></select></div></div>
      {loading ? <PageState>Loading approval requests…</PageState> : requests.length === 0 && !error ? <PageState>No approval requests are available in your inbox or submitted history.</PageState> : filtered.length === 0 ? <PageState>No requests match this status filter.</PageState> : <div className="workspace-approval-list">{filtered.map((request) => {
        const payload = request.action_payload || {}
        const processName = typeof payload.process_name === 'string' ? payload.process_name : ''
        const pid = typeof payload.pid === 'number' ? payload.pid : null
        const agent = request.agent_id == null ? undefined : agentById.get(request.agent_id)
        const status = displayStatus(request)
        return <article className="workspace-approval-card" key={request.approval_uid}><div className="workspace-approval-top"><div><span className="workspace-approval-type"><ShieldCheck size={13} />{request.action_type.replaceAll('_', ' ')}</span><h4>{processName || request.action_type.replaceAll('_', ' ')}</h4><p>{pid !== null ? `PID ${pid}` : 'Target details are not available in this request'}{agent ? ` · ${agent.name}` : request.agent_id != null ? ` · Agent ID ${request.agent_id}` : ''}</p></div><StatusBadge status={status} /></div>
          <div className="workspace-approval-meta"><span>Requester <strong>User ID {request.requested_by_user_id}</strong></span><span>Requested <strong>{dateTime(request.created_at)}</strong></span><span>Risk <strong className={`risk-${request.risk_level}`}>{request.risk_level}</strong></span>{request.expires_at && <span>Expires <strong>{dateTime(request.expires_at)}</strong></span>}</div>
          {request.reason && <p className="workspace-approval-reason">{request.reason}</p>}{request.decision_reason && <p className="workspace-approval-decision">Decision: {request.decision_reason}</p>}
          {request.can_decide && status === 'pending' && <div className="workspace-decision-actions"><button className="workspace-approve-button" type="button" disabled={Boolean(busyUid)} onClick={() => void decide(request, 'approve')}><Check size={14} />{busyUid === request.approval_uid ? 'Submitting…' : 'Approve and queue'}</button><button className="workspace-reject-button" type="button" disabled={Boolean(busyUid)} onClick={() => void decide(request, 'reject')}><X size={14} />Reject</button></div>}
          {!request.can_decide && status === 'pending' && <p className="workspace-permission-note"><CircleAlert size={13} />Awaiting a decision from an authorized approver.</p>}
        </article>
      })}</div>}
    </section>
  </section>
}

export function NotificationsPage({ token, agents, refreshKey }: { token: string; agents: Agent[]; refreshKey: number }) {
  const [localRefresh, setLocalRefresh] = useState(0)
  const [notifications, setNotifications] = useState<NotificationRecord[]>([])
  const [unreadCount, setUnreadCount] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [busyAll, setBusyAll] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [filter, setFilter] = useState<'all' | 'unread' | 'read'>('all')

  useEffect(() => {
    let cancelled = false
    async function load() {
      setLoading(true); setError('')
      try {
        const [items, count] = await Promise.all([
          apiRequest<NotificationRecord[]>('/notifications?unread_only=false&limit=100', token),
          apiRequest<UnreadCount>('/notifications/unread-count', token),
        ])
        if (!cancelled) { setNotifications(items); setUnreadCount(count.unread_count) }
      } catch (reason) { if (!cancelled) setError(errorText(reason)) }
      finally { if (!cancelled) setLoading(false) }
    }
    void load()
    return () => { cancelled = true }
  }, [token, refreshKey, localRefresh])

  async function markRead(notification: NotificationRecord) {
    if (notification.is_read || busyId !== null || busyAll) return
    setBusyId(notification.id); setError(''); setSuccess('')
    try {
      const updated = await apiPatchRequest<NotificationRecord>(`/notifications/${notification.id}/read`, token)
      setNotifications((current) => current.map((item) => item.id === updated.id ? updated : item))
      const count = await apiRequest<UnreadCount>('/notifications/unread-count', token)
      setUnreadCount(count.unread_count)
      setSuccess('Notification marked as read.')
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusyId(null) }
  }

  async function markAllRead() {
    if (busyId !== null || busyAll || unreadCount === null || unreadCount === 0) return
    setBusyAll(true); setError(''); setSuccess('')
    try {
      const result = await apiPatchRequest<MarkAllResult>('/notifications/read-all', token)
      const [items, count] = await Promise.all([
        apiRequest<NotificationRecord[]>('/notifications?unread_only=false&limit=100', token),
        apiRequest<UnreadCount>('/notifications/unread-count', token),
      ])
      setNotifications(items); setUnreadCount(count.unread_count)
      setSuccess(result.updated_count ? `${result.updated_count} notifications marked as read.` : 'There were no unread notifications to update.')
    } catch (reason) { setError(errorText(reason)) }
    finally { setBusyAll(false) }
  }

  const filtered = notifications.filter((item) => filter === 'all' || (filter === 'unread' ? !item.is_read : item.is_read))
  const agentById = new Map(agents.map((agent) => [agent.id, agent]))

  return <section className="workspace-page">
    <PageHeader eyebrow="WORKSPACE INBOX" title="Notifications" description="Review platform notifications and update their read state." onRefresh={() => setLocalRefresh((value) => value + 1)} refreshing={loading} />
    {error && <PageState tone="error">{error}</PageState>}{success && <PageState>{success}</PageState>}
    <div className="workspace-metrics"><article><span>Unread</span><strong>{unreadCount ?? '—'}</strong><small>Exact count from the unread-count endpoint</small></article><article><span>Loaded</span><strong>{loading || error ? '—' : notifications.length}</strong><small>Most recent notifications · maximum 100</small></article><article><span>Unread in loaded list</span><strong>{loading || error ? '—' : notifications.filter((item) => !item.is_read).length}</strong><small>Subset of loaded records</small></article></div>
    <section className="workspace-panel"><div className="workspace-panel-heading"><div><h3>Notification history</h3><p>Read and unread records returned for your account.</p></div><div className="workspace-heading-actions"><div className="workspace-filter" role="group" aria-label="Filter notifications">{(['all', 'unread', 'read'] as const).map((value) => <button key={value} className={filter === value ? 'is-active' : ''} type="button" onClick={() => setFilter(value)}>{value[0].toUpperCase() + value.slice(1)}</button>)}</div><button className="workspace-small-action" type="button" disabled={busyAll || busyId !== null || unreadCount === null || unreadCount === 0} onClick={() => void markAllRead()}>{busyAll ? 'Updating…' : 'Mark all as read'}</button></div></div>
      {loading ? <PageState>Loading notifications…</PageState> : notifications.length === 0 && !error ? <PageState>No notifications have been returned.</PageState> : filtered.length === 0 ? <PageState>{`No ${filter} notifications in the loaded records.`}</PageState>: <div className="workspace-notification-list">{filtered.map((item) => {
        const agent = item.agent_id == null ? undefined : agentById.get(item.agent_id)
        return <article key={item.id} className={`workspace-notification${item.is_read ? ' is-read' : ' is-unread'}`}><div className="workspace-notification-icon"><Bell size={16} /></div><div className="workspace-notification-content"><div className="workspace-notification-top"><h4>{item.title}</h4><StatusBadge status={item.is_read ? 'read' : 'unread'} /></div><p>{item.message}</p><div className="workspace-notification-meta"><span>{item.event_type.replaceAll('_', ' ')}</span><span><Clock3 size={12} />{dateTime(item.created_at)}</span><span>{item.agent_id == null ? 'No related agent' : agent ? agent.name : `Agent ID ${item.agent_id}`}</span></div></div><div className="workspace-notification-actions">{!item.is_read && <button type="button" className="workspace-icon-action" title="Mark as read" aria-label={`Mark ${item.title} as read`} disabled={busyAll || busyId !== null} onClick={() => void markRead(item)}>{busyId === item.id ? <RefreshCw size={14} className="is-spinning" /> : <CheckCheck size={14} />}</button>}</div></article>
      })}</div>}
    </section>
  </section>
}

export function CapabilityRegistryPage({ token, agents, refreshKey }: { token: string; agents: Agent[]; refreshKey: number }) {
  const [localRefresh, setLocalRefresh] = useState(0)
  const [registered, setRegistered] = useState<CapabilityDefinition[]>([])
  const [types, setTypes] = useState<CapabilityType[]>([])
  const [assignments, setAssignments] = useState<Array<{ agent: Agent; capabilities: AssignedCapability[] }>>([])
  const [loading, setLoading] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [search, setSearch] = useState('')

  useEffect(() => {
    let cancelled = false
    async function load() {
      setLoading(true); setErrors([])
      const [registeredResult, typesResult, ...agentResults] = await Promise.allSettled([
        apiRequest<CapabilityDefinition[]>('/capabilities/registry', token),
        apiRequest<CapabilityType[]>('/capabilities', token),
        ...agents.map((agent) => apiRequest<AgentCapabilityResponse>(`/agents/${agent.id}/capabilities`, token)),
      ])
      if (!cancelled) {
        const nextErrors: string[] = []
        if (registeredResult.status === 'fulfilled') setRegistered(registeredResult.value)
        else { setRegistered([]); nextErrors.push(`Registered capabilities: ${errorText(registeredResult.reason)}`) }
        if (typesResult.status === 'fulfilled') setTypes(typesResult.value)
        else { setTypes([]); nextErrors.push(`Supported agent types: ${errorText(typesResult.reason)}`) }
        const nextAssignments: Array<{ agent: Agent; capabilities: AssignedCapability[] }> = []
        agentResults.forEach((result, index) => {
          const agent = agents[index]
          if (result.status === 'fulfilled') nextAssignments.push({ agent, capabilities: result.value.capabilities })
          else nextErrors.push(`${agent.name} assignments: ${errorText(result.reason)}`)
        })
        setAssignments(nextAssignments); setErrors(nextErrors)
      }
      if (!cancelled) setLoading(false)
    }
    void load()
    return () => { cancelled = true }
  }, [token, agents, refreshKey, localRefresh])

  const allAssignmentsLoaded = errors.every((item) => item.startsWith('Registered capabilities:') || item.startsWith('Supported agent types:')) && assignments.length === agents.length
  const assignmentTotal = allAssignmentsLoaded ? assignments.reduce((sum, item) => sum + item.capabilities.length, 0) : null
  const query = search.trim().toLowerCase()
  const visibleRegistered = registered.filter((item) => `${item.name} ${item.capability_key} ${item.description} ${item.category}`.toLowerCase().includes(query))
  const visibleTypes = types.filter((item) => `${item.name} ${item.agent_type} ${item.description} ${item.capabilities.join(' ')}`.toLowerCase().includes(query))
  const visibleAssignments = assignments.map((group) => ({ ...group, capabilities: group.capabilities.filter((item) => `${item.name} ${item.capability_key} ${item.description} ${item.category} ${group.agent.name}`.toLowerCase().includes(query)) })).filter((group) => group.capabilities.length > 0)

  return <section className="workspace-page">
    <PageHeader eyebrow="PLATFORM CATALOG" title="Capability Registry" description="Browse registered capability definitions and separately reported per-agent assignments. This view is read-only." onRefresh={() => setLocalRefresh((value) => value + 1)} refreshing={loading} />
    {errors.map((error) => <PageState key={error} tone="error">{error}</PageState>)}
    <div className="workspace-metrics"><article><span>Registered capabilities</span><strong>{loading || errors.some((item) => item.startsWith('Registered capabilities:')) ? '—' : registered.length}</strong><small>Active registry definitions</small></article><article><span>Supported agent types</span><strong>{loading || errors.some((item) => item.startsWith('Supported agent types:')) ? '—' : types.length}</strong><small>Static type catalog</small></article><article><span>Assigned capabilities</span><strong>{loading ? '—' : assignmentTotal ?? 'Partial'}</strong><small>{allAssignmentsLoaded ? `Across ${agents.length} accessible agents` : 'Some assignments could not be loaded'}</small></article></div>
    <label className="workspace-search"><Search size={14} /><input aria-label="Search capability registry" placeholder="Search capabilities, agent types, descriptions, or agents" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
    <section className="workspace-panel"><div className="workspace-panel-heading"><div><p className="process-kicker">REGISTERED DEFINITIONS</p><h3>Active capabilities</h3><p>Definitions returned by the database-backed capability registry.</p></div><span className="workspace-section-tag"><Layers3 size={13} />Registry</span></div>
      {loading && registered.length === 0 ? <PageState>Loading registered capabilities…</PageState> : visibleRegistered.length === 0 ? <PageState>{registered.length ? 'No registered capabilities match the search.' : 'No active registered capabilities were returned.'}</PageState> : <div className="workspace-capability-grid">{visibleRegistered.map((item) => <article className="workspace-capability-card" key={item.id}><div className="workspace-capability-card-top"><span className="workspace-capability-key">{item.capability_key}</span><StatusBadge status={item.is_active ? 'registered' : 'inactive'} /></div><h4>{item.name}</h4><p>{item.description}</p><div className="workspace-capability-meta"><span>{item.category}</span><span>{item.requires_desktop_agent ? 'Requires desktop agent' : 'No desktop agent required'}</span></div></article>)}</div>}
    </section>
    <section className="workspace-panel"><div className="workspace-panel-heading"><div><p className="process-kicker">SUPPORTED TYPES</p><h3>Agent type catalog</h3><p>Static capabilities advertised for each registered agent type.</p></div><span className="workspace-section-tag">Type definitions</span></div>
      {visibleTypes.length === 0 ? <PageState>{types.length ? 'No agent types match the search.' : 'No agent type definitions were returned.'}</PageState> : <div className="workspace-type-grid">{visibleTypes.map((item) => <article className="workspace-type-card" key={item.agent_type}><div><h4>{item.name}</h4><span className="workspace-capability-key">{item.agent_type}</span></div><p>{item.description}</p><small>{item.requires_desktop_agent ? 'Requires a desktop agent' : 'Does not require a desktop agent'}</small><ul>{item.capabilities.map((capability) => <li key={capability}>{capability.replaceAll('_', ' ')}</li>)}</ul></article>)}</div>}
    </section>
    <section className="workspace-panel"><div className="workspace-panel-heading"><div><p className="process-kicker">AGENT-REPORTED</p><h3>Assigned capabilities</h3><p>Assignments reported by each accessible agent, including enabled state and last report.</p></div><span className="workspace-section-tag">{assignments.length} agents returned</span></div>
      {loading && assignments.length === 0 ? <PageState>Loading agent assignments…</PageState> : agents.length === 0 ? <PageState>No accessible agents are available to report capability assignments.</PageState> : visibleAssignments.length === 0 ? <PageState>{assignmentTotal === 0 ? 'No capability assignments were reported by these agents.' : 'No assigned capabilities match this search or the current API results.'}</PageState> : <div className="workspace-table-wrap"><table className="workspace-table"><thead><tr><th>Capability</th><th>Agent</th><th>Category</th><th>Assignment</th><th>Version</th><th>Last reported</th></tr></thead><tbody>{visibleAssignments.flatMap((group) => group.capabilities.map((item) => <tr key={`${group.agent.id}-${item.capability_id}`}><td><strong>{item.name}</strong><small>{item.capability_key}</small></td><td>{group.agent.name}<small>Agent ID {group.agent.id}</small></td><td>{item.category}</td><td><StatusBadge status={item.is_enabled ? 'enabled' : 'disabled'} /></td><td>{item.version || '—'}</td><td>{dateTime(item.last_reported_at)}</td></tr>))}</tbody></table></div>}
    </section>
  </section>
}
