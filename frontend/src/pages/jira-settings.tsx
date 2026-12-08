import { useEffect, useState } from 'react'
import { api, type JiraHealth } from '@/api/client'
import { ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { reasonLabel } from '@/lib/inventory'

export function JiraSettings({ csrf, demo }: { csrf: string; demo: boolean }) {
  const [health, setHealth] = useState<JiraHealth | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const abort = new AbortController()
    void api.jiraHealth(abort.signal).then(setHealth).catch((failure) => {
      if (!abort.signal.aborted) setError(failure)
    })
    return () => abort.abort()
  }, [reload])

  async function toggle() {
    if (!health) return
    setBusy(true)
    setError(null)
    try {
      await api.updateWorkspace({ jira_auto_close: !health.auto_close }, csrf)
      setReload((value) => value + 1)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel">
    <div className="section-heading"><h2>Jira integration</h2>
      <Button variant="outline" onClick={() => { setError(null); setReload(reload + 1) }}>Refresh Jira health</Button>
    </div>
    {error !== null && <ErrorNotice error={error} />}
    {!health && error === null && <Loading label="Loading Jira health…" />}
    {health && <>
      <dl>
        <div><dt>Mode</dt><dd>{reasonLabel(health.mode)}</dd></div>
        <div><dt>Writes enabled</dt><dd>{health.writes_enabled ? 'Yes' : 'No'}</dd></div>
        <div><dt>Auto-close after recovery</dt><dd>{health.auto_close ? 'On' : 'Off'}</dd></div>
        <div><dt>Pending deliveries</dt><dd>{health.pending}</dd></div>
        <div><dt>Failed deliveries</dt><dd>{health.errors}</dd></div>
        <div><dt>Unconfirmed remote outcomes</dt><dd>{health.unknown_remote}</dd></div>
        {health.last_error && <div><dt>Last error</dt><dd>{reasonLabel(health.last_error)}</dd></div>}
      </dl>
      {!demo && health.mode !== 'disabled' && <Button variant="outline" disabled={busy}
        onClick={() => void toggle()}>{health.auto_close ? 'Turn off Jira auto-close' : 'Turn on Jira auto-close'}</Button>}
    </>}
  </section>
}
