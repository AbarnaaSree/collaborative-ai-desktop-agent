import { useEffect, useState } from 'react'
import { CheckCircle2, Fingerprint, LockKeyhole, LogOut, Mail, MonitorCog, ShieldCheck, UserRound } from 'lucide-react'
import { apiRequest } from '../../api'

interface AuthenticatedUser {
  id: number
  email: string
  full_name: string
  is_active: boolean
}

function AccountState({ children, error = false }: { children: string; error?: boolean }) {
  return <div className={`account-state${error ? ' is-error' : ''}`} role={error ? 'alert' : 'status'}>{children}</div>
}

function SectionHeading({ icon: Icon, eyebrow, title, description }: { icon: typeof UserRound; eyebrow: string; title: string; description: string }) {
  return <div className="account-section-heading"><div className="account-section-icon"><Icon size={17} /></div><div><span>{eyebrow}</span><h3>{title}</h3><p>{description}</p></div></div>
}

export function AccountPage({ token, onSignOut }: { token: string; onSignOut: () => void }) {
  const [user, setUser] = useState<AuthenticatedUser | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    async function loadAccount() {
      setLoading(true)
      setError('')
      try {
        const currentUser = await apiRequest<AuthenticatedUser>('/auth/me', token)
        if (!cancelled) setUser(currentUser)
      } catch (reason) {
        if (!cancelled) {
          setUser(null)
          setError(reason instanceof Error ? reason.message : 'Unable to load account information.')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void loadAccount()
    return () => { cancelled = true }
  }, [token])

  return <section className="account-page">
    <div className="account-overview-banner"><div className="account-overview-mark"><UserRound size={20} /></div><div><span>AUTHENTICATED ACCOUNT</span><h2>{loading ? 'Loading account…' : user?.full_name ?? 'Account information unavailable'}</h2><p>{loading ? 'Retrieving your account details.' : user?.email ?? (error ? 'The current-user endpoint could not be reached.' : 'No account details were returned.')}</p></div>{user && <span className={`account-state-badge ${user.is_active ? 'is-active' : 'is-inactive'}`}><i />{user.is_active ? 'Active' : 'Inactive'}</span>}</div>

    {error && <AccountState error>{error}</AccountState>}
    {!loading && !error && !user && <AccountState>No user information was returned for this authenticated session.</AccountState>}

    <div className="account-content-grid">
      <section className="account-panel"><SectionHeading icon={Fingerprint} eyebrow="IDENTITY" title="Account overview" description="Information returned by the authenticated current-user endpoint." />
        {loading ? <AccountState>Loading account information…</AccountState> : user && <dl className="account-detail-list"><div><dt>Display name</dt><dd>{user.full_name}</dd></div><div><dt>Email address</dt><dd><Mail size={13} />{user.email}</dd></div><div><dt>User ID</dt><dd className="account-id">{user.id}</dd></div><div><dt>Account status</dt><dd><span className={`account-state-badge ${user.is_active ? 'is-active' : 'is-inactive'}`}><i />{user.is_active ? 'Active' : 'Inactive'}</span></dd></div></dl>}
        <div className="account-readonly-note"><LockKeyhole size={14} /><span>Profile information is read-only. The backend does not currently provide profile update endpoints.</span></div>
      </section>

      <section className="account-panel"><SectionHeading icon={ShieldCheck} eyebrow="SECURITY" title="Authentication" description="Current sign-in state and available account actions." />
        <div className="account-auth-status"><span className="account-auth-check"><CheckCircle2 size={16} /></span><div><strong>Authenticated</strong><small>Signed in for this browser session.</small></div></div>
        <div className="account-auth-details"><div><span>Sign-in identity</span><strong>{loading ? 'Loading…' : user?.email ?? 'Unavailable'}</strong></div><div><span>Password management</span><strong>Not available in this application</strong></div></div>
        <div className="account-readonly-note"><LockKeyhole size={14} /><span>Session credentials are not displayed. Password change and multi-factor settings are not supported by the current API.</span></div>
        <button className="account-signout-button" type="button" onClick={onSignOut}><LogOut size={15} />Sign out</button>
      </section>
    </div>
  </section>
}

export function SettingsPage({ sidebarCollapsed, onSidebarCollapsedChange, persistenceError }: {
  sidebarCollapsed: boolean
  onSidebarCollapsedChange: (collapsed: boolean) => void
  persistenceError: string
}) {
  return <section className="account-page">
    <div className="account-page-intro"><div><p className="process-kicker">APPLICATION PREFERENCES</p><h2>Settings</h2><p>Adjust the workspace navigation preference used by this application.</p></div></div>
    <section className="account-panel settings-panel"><SectionHeading icon={MonitorCog} eyebrow="WORKSPACE DISPLAY" title="Navigation" description="The sidebar preference is stored locally in this browser and restored when you return." />
      <div className="settings-preference-row"><div className="settings-preference-icon"><MonitorCog size={17} /></div><div className="settings-preference-copy"><strong>Collapsed sidebar</strong><p>Use a compact navigation rail to give the workspace more room.</p><small>Current state: {sidebarCollapsed ? 'Collapsed' : 'Expanded'}</small></div><button className={`settings-toggle${sidebarCollapsed ? ' is-on' : ''}`} type="button" role="switch" aria-checked={sidebarCollapsed} aria-label="Collapsed sidebar" onClick={() => onSidebarCollapsedChange(!sidebarCollapsed)}><span /></button></div>
      {persistenceError ? <AccountState error>{persistenceError}</AccountState> : <p className="settings-saved-note"><CheckCircle2 size={13} />This preference is saved on this device automatically.</p>}
    </section>
    <section className="account-panel settings-limits-panel"><SectionHeading icon={LockKeyhole} eyebrow="ACCOUNT CONTROLS" title="Unavailable settings" description="These controls are not offered because the current application has no supporting endpoint." /><div className="settings-limit-grid"><div><strong>Profile editing</strong><span>Name and email are read-only.</span></div><div><strong>Password and MFA</strong><span>No password or multi-factor workflow is available.</span></div><div><strong>Notifications</strong><span>Notification preferences are not configurable here.</span></div><div><strong>Theme</strong><span>The operations-console theme is fixed by the application.</span></div></div></section>
  </section>
}
