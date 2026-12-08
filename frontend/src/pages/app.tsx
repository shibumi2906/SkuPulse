import { useEffect, useState, type FormEvent } from 'react'
import { Activity, Bell, Boxes, ChartColumn, Clock3, Database, Layers3, LogOut, Package, RefreshCw, Server, ShieldCheck } from 'lucide-react'
import { api, ApiError, type Health, type Session, type Workspace } from '@/api/client'
import { ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { Catalog } from '@/pages/catalog'
import { DataSettings } from '@/pages/data-settings'
import { InventoryRunway } from '@/pages/inventory-runway'
import { InventorySettings } from '@/pages/inventory-settings'
import { Incidents } from '@/pages/incidents'
import { AiProviderHealth } from '@/pages/intelligence'
import { JiraSettings } from '@/pages/jira-settings'
import { Overview } from '@/pages/overview'
import { useInventoryJobs } from '@/lib/inventory'

type View =
  | { state: 'loading' }
  | { state: 'unavailable'; error: unknown }
  | { state: 'signed-out'; health: Health }
  | { state: 'ready'; health: Health; session: Session; workspace: Workspace }

const timestamp = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
})

const screens = [
  { id: 'workspace', label: 'Workspace', Icon: Layers3 },
  { id: 'overview', label: 'Overview', Icon: ChartColumn },
  { id: 'inventory', label: 'Inventory Runway', Icon: Boxes },
  { id: 'incidents', label: 'Incidents', Icon: Bell },
  { id: 'catalog', label: 'Catalog', Icon: Package },
  { id: 'data', label: 'Data & Settings', Icon: Database },
] as const

export function App() {
  const [view, setView] = useState<View>({ state: 'loading' })
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [hash, setHash] = useState(location.hash)
  const incidentId = /^\/incidents\/([^/]+)\/?$/.exec(location.pathname)?.[1]
  const screen = incidentId ? 'incidents' : screens.find(({ id }) => id === hash.slice(1))?.id ?? 'workspace'
  const inventoryJobs = useInventoryJobs(view.state === 'ready' ? view.session.csrf_token : null)

  const revision = inventoryJobs.revision
  useEffect(() => {
    if (!revision) return
    const controller = new AbortController()
    void api.workspace(controller.signal).then((workspace) => {
      if (!controller.signal.aborted) {
        setView((current) => current.state === 'ready' ? { ...current, workspace } : current)
      }
    }).catch(() => { /* Retain the last confirmed workspace timestamp on refresh failure. */ })
    return () => controller.abort()
  }, [revision])

  useEffect(() => {
    const navigate = () => setHash(location.hash)
    window.addEventListener('hashchange', navigate)
    return () => window.removeEventListener('hashchange', navigate)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller

    async function connect() {
      try {
        const health = await api.health(signal)
        let session: Session
        try {
          session = await api.session(signal)
        } catch (failure) {
          if (!(failure instanceof ApiError) || failure.status !== 401) throw failure
          if (health.mode === 'local') {
            setView({ state: 'signed-out', health })
            return
          }
          session = await api.login({}, signal)
        }
        const workspace = await api.workspace(signal)
        setView({ state: 'ready', health, session, workspace })
      } catch (failure) {
        if (!signal.aborted) setView({ state: 'unavailable', error: failure })
      }
    }
    void connect()
    return () => controller.abort()
  }, [retry])

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (view.state !== 'signed-out') return
    const password = new FormData(event.currentTarget).get('password')?.toString()
    setBusy(true)
    setError(null)
    try {
      await api.login(view.health.mode === 'local' ? { password } : {})
      reconnect()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    if (view.state !== 'ready') return
    setBusy(true)
    setError(null)
    try {
      await api.logout(view.session.csrf_token)
      setView({ state: 'signed-out', health: view.health })
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        setView({ state: 'signed-out', health: view.health })
      } else {
        setError(failure)
      }
    } finally {
      setBusy(false)
    }
  }

  async function refresh() {
    if (view.state !== 'ready') return
    setBusy(true)
    setError(null)
    try {
      const [health, session, workspace] = await Promise.all([
        api.health(), api.session(), api.workspace(),
      ])
      setView({ state: 'ready', health, session, workspace })
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        setView({ state: 'signed-out', health: view.health })
      } else {
        setError(failure)
      }
    } finally {
      setBusy(false)
    }
  }

  function reconnect() {
    setError(null)
    setView({ state: 'loading' })
    setRetry((version) => version + 1)
  }

  const health = 'health' in view ? view.health : null

  return (
    <div className="layout">
      <a className="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault()
        document.getElementById('main-content')?.focus()
      }}>Skip to content</a>
      <aside className="sidebar">
        <div className="brand"><span><Activity aria-hidden="true" /></span>SkuPulse</div>
        {view.state === 'ready' && (
          <nav aria-label="Workspace">
            {screens.map(({ id, label, Icon }) => <a key={id}
              href={`/#${id}`} aria-current={screen === id ? 'page' : undefined}>
              <Icon aria-hidden="true" />{label}
            </a>)}
          </nav>
        )}
      </aside>

      <div className="content">
        <header className="topbar">
          {health && <span className="mode">{health.mode.toUpperCase()}</span>}
          {view.state === 'ready' && screen !== 'workspace' && <span className="header-time">
            <time dateTime={view.workspace.as_of}>{timestamp.format(new Date(view.workspace.as_of))} UTC</time>
            {screen !== 'overview' && inventoryJobs.busy && <span role="status"> Refreshing data…</span>}
          </span>}
          {view.state === 'ready' && (
            <Button variant="outline" onClick={() => void signOut()} disabled={busy}>
              <LogOut size={16} aria-hidden="true" /> Sign out
            </Button>
          )}
        </header>

        <main id="main-content" tabIndex={-1}>
          {view.state === 'loading' && <Loading />}
          {view.state === 'unavailable' && (
            <section className="panel login-panel">
              <h1>Workspace unavailable</h1>
              <ErrorNotice error={view.error} />
              <Button variant="outline" onClick={reconnect}>
                <RefreshCw size={16} aria-hidden="true" /> Retry
              </Button>
            </section>
          )}
          {view.state === 'signed-out' && (
            <section className="panel login-panel">
              <ShieldCheck className="panel-icon" aria-hidden="true" />
              <h1>{view.health.mode === 'local' ? 'Sign in' : 'Open demo workspace'}</h1>
              <form onSubmit={signIn}>
                {view.health.mode === 'local' && (
                  <label>Password
                    <input name="password" type="password" autoComplete="current-password"
                      maxLength={1024} required />
                  </label>
                )}
                {error !== null && <ErrorNotice error={error} />}
                <Button type="submit" disabled={busy}>
                  {busy ? 'Signing in…' : view.health.mode === 'local' ? 'Sign in' : 'Open demo'}
                </Button>
              </form>
            </section>
          )}
          {view.state === 'ready' && screen === 'catalog' && <Catalog />}
          {view.state === 'ready' && screen === 'overview' && <Overview
            demo={view.health.mode === 'demo'} jobs={inventoryJobs} />}
          {view.state === 'ready' && screen === 'inventory' && <InventoryRunway revision={inventoryJobs.revision} />}
          {view.state === 'ready' && screen === 'incidents' && <Incidents
            id={incidentId} csrf={view.session.csrf_token} revision={inventoryJobs.revision} />}
          {view.state === 'ready' && screen === 'data' && <DataSettings
            workspace={view.workspace} csrf={view.session.csrf_token}
            onWorkspaceChanged={(workspace) => setView({ ...view, workspace })}>
            <InventorySettings csrf={view.session.csrf_token} />
            <JiraSettings csrf={view.session.csrf_token} demo={view.health.mode === 'demo'} />
            <AiProviderHealth />
          </DataSettings>}
          {view.state === 'ready' && screen === 'workspace' && (
            <>
              <div className="page-heading">
                <h1>Workspace</h1>
                <Button variant="outline" onClick={() => void refresh()} disabled={busy}>
                  <RefreshCw size={16} aria-hidden="true" /> Refresh
                </Button>
              </div>
              {error !== null && <ErrorNotice error={error} />}
              <div className="cards">
                <section className="panel">
                  <Server className="panel-icon" aria-hidden="true" />
                  <h2>API status</h2>
                  <p className="connected"><span />Connected</p>
                </section>
                <section className="panel">
                  <Clock3 className="panel-icon" aria-hidden="true" />
                  <h2>Business time</h2>
                  <p><time dateTime={view.workspace.as_of}>
                    {timestamp.format(new Date(view.workspace.as_of))} UTC
                  </time></p>
                  <dl>
                    <div><dt>Workspace timezone</dt><dd>{view.workspace.timezone}</dd></div>
                    <div><dt>Base currency</dt><dd>{view.workspace.base_currency}</dd></div>
                  </dl>
                </section>
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  )
}
