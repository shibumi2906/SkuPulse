import { useEffect, useState, type FormEvent } from 'react'
import { api, type Account, type IncidentAction } from '@/api/client'
import { EmptyNotice, ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { IncidentAnalysis } from '@/pages/intelligence'
import { quantity, reasonLabel, utcTime } from '@/lib/inventory'

const SIZE = 20
type IncidentPage = Awaited<ReturnType<typeof api.incidents>>
type Detail = Awaited<ReturnType<typeof api.incident>>
type Timeline = Awaited<ReturnType<typeof api.incidentEvents>>

const actionLabels = {
  ACK: 'Acknowledge',
  START: 'Start work',
  SNOOZE: 'Snooze',
  UNSNOOZE: 'Unsnooze',
  DISMISS: 'Dismiss',
  RECONCILE: 'Reconcile charge',
  CLOSE_WORKFLOW: 'Close workflow',
} satisfies Record<IncidentAction['action'], string>

const ruleLabels = {
  INV_STOCKOUT: 'Stockout risk', DATA_STALE: 'Stale data', ADS_ACOS: 'ACoS spike',
  SALES_CONVERSION: 'Conversion drop', SALES_RETURNS: 'Returns rate spike',
  PRICE_MAP: 'Advertised price policy deviation', OFFER_LOST: 'Featured offer lost',
  FEE_VARIANCE: 'Marketplace fee variance', SLA_PENALTY: 'Confirmed SLA charge',
} as const

function pagination(offset: number, total: number, setOffset: (value: number) => void) {
  return <div className="pagination">
    <span>{total} total</span>
    <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - SIZE)}>Previous</Button>
    <Button variant="outline" disabled={offset + SIZE >= total} onClick={() => setOffset(offset + SIZE)}>Next</Button>
  </div>
}

function Filter({ name, label, values, initial = '' }: {
  name: string; label: string; values: readonly string[]; initial?: string
}) {
  return <label>{label}<select name={name} defaultValue={initial}>
    <option value="">All</option>
    {values.map((value) => <option key={value} value={value}>{reasonLabel(value)}</option>)}
  </select></label>
}

function IncidentList({ revision }: { revision: number }) {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [page, setPage] = useState<IncidentPage | null>(null)
  const [filters, setFilters] = useState({ business_state: 'ACTIVE' } as Record<string, string>)
  const [offset, setOffset] = useState(0)
  const [reload, setReload] = useState(0)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    const controller = new AbortController()
    void api.accounts(controller.signal).then(setAccounts).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [reload])

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    void api.incidents(new URLSearchParams({ ...filters, limit: String(SIZE), offset: String(offset) }),
      controller.signal).then(setPage).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [filters, offset, revision, reload])

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setFilters(Object.fromEntries([...fields].filter(([, value]) => value).map(([key, value]) => [key, String(value)])))
    setOffset(0)
  }

  return <>
    <div className="page-heading"><h1>Incidents</h1></div>
    <form className="panel filters" onSubmit={search}>
      <Filter name="business_state" label="Business status" values={['ACTIVE', 'RESOLVED']} initial="ACTIVE" />
      <Filter name="workflow_state" label="Workflow" values={['OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS', 'SNOOZED', 'DISMISSED', 'DONE']} />
      <Filter name="severity" label="Severity" values={['CRITICAL', 'WARNING']} />
      <label>Rule<select name="rule_type"><option value="">All rules</option>
        {Object.entries(ruleLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>Account<select name="account_id"><option value="">All accounts</option>
        {accounts.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <Button type="submit">Apply filters</Button>
    </form>
    {error !== null && <div className="panel"><ErrorNotice error={error} />
      <Button variant="outline" onClick={() => setReload(reload + 1)}>Retry</Button>
    </div>}
    {!page && error === null && <Loading label="Loading incidents…" />}
    {page && <section className="panel" aria-label="Incident results">
      {!page.items.length ? <EmptyNotice message="No incidents match these filters." /> :
        <div className="table-scroll" role="region" aria-label="Incidents table" tabIndex={0}>
          <table><thead><tr><th>Incident</th><th>Account</th><th>Severity</th><th>Business status</th>
            <th>Workflow</th><th>Jira delivery</th><th>First seen</th></tr></thead>
            <tbody>{page.items.map((row) => <tr key={row.id}>
              <td><a className="text-link" href={`/incidents/${row.id}`}>{row.sku ?? row.account.name} · {ruleLabels[row.rule_type]}</a></td>
              <td>{row.account.name}</td>
              <td><span className={`risk-chip risk-${row.severity.toLowerCase()}`}>{reasonLabel(row.severity)}</span></td>
              <td>{reasonLabel(row.business_state)}</td><td>{reasonLabel(row.workflow_state)}</td>
              <td>{reasonLabel(row.delivery_state)}</td>
              <td>{utcTime(row.first_seen_at)}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      {pagination(offset, page.total, setOffset)}
    </section>}
  </>
}

const evidenceLabels: Record<string, string> = {
  available_qty: 'Available stock', velocity: 'Units per day', days_of_supply: 'Days of supply',
  first_shortage_day: 'First shortage day', snapshot_at: 'Stock snapshot', sales_watermark: 'Last finalized sales',
  lead_time_days: 'Lead time (days)', confidence: 'Demand confidence', stale_hours: 'Freshness threshold (hours)',
  external_event_id: 'Charge event', actual_amount: 'Actual charge', expected_amount: 'Expected charge',
  variance_pct: 'Fee variance (%)', order_ref: 'Order reference', evidence_reference: 'Reconciliation reference',
  map_price: 'Configured advertised price', map_currency: 'Policy currency', comparable_offer_price: 'Observed advertised offer',
  has_buy_box: 'Featured offer held', previous_has_buy_box: 'Previously held featured offer',
  business_date: 'Business date', current_pct: 'Current rate (%)', baseline_pct: 'Mean baseline rate (%)',
  delta_points: 'Change (percentage points)', baseline_count: 'Complete baseline days', z_score: 'Z-score',
  original_currency: 'Original currency', baseline_ad_revenue: 'Mean baseline ad revenue',
  last_complete_at: 'Latest complete observation', dataset: 'Dataset', quality_reasons: 'Data quality',
}

function Evidence({ row }: { row: Detail }) {
  return <section className="panel">
    <h2>Evidence</h2>
    <dl>{Object.entries(evidenceLabels).flatMap(([key, label]) => {
      const value = row.evidence[key]
      if (value == null || Array.isArray(value) && !value.length) return []
      const display = ['days_of_supply', 'velocity', 'current_pct', 'baseline_pct', 'delta_points', 'z_score', 'baseline_ad_revenue'].includes(key) ? quantity(String(value))
        : Array.isArray(value) ? value.map(reasonLabel).join(', ')
        : key.endsWith('_at') || key === 'sales_watermark' ? utcTime(String(value))
        : key === 'confidence' || key === 'dataset' ? reasonLabel(String(value)) : String(value)
      return <div key={key}><dt>{label}</dt><dd>{display}</dd></div>
    })}</dl>
    <details><summary>All evidence fields</summary>
      <pre className="incident-evidence">{JSON.stringify(row.evidence, null, 2)}</pre>
    </details>
  </section>
}

function IncidentDetail({ id, csrf, revision }: { id: string; csrf: string; revision: number }) {
  const [row, setRow] = useState<Detail | null>(null)
  const [events, setEvents] = useState<Timeline | null>(null)
  const [offset, setOffset] = useState(0)
  const [reload, setReload] = useState(0)
  const [error, setError] = useState<unknown>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [action, setAction] = useState<IncidentAction['action'] | ''>('')
  const [jiraError, setJiraError] = useState<unknown>(null)
  const [jiraMessage, setJiraMessage] = useState('')
  const [linking, setLinking] = useState(false)
  const jiraMode = row?.jira?.mode
  const analysisPending = row?.ai?.status === 'PENDING'

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    void Promise.all([
      api.incident(id, controller.signal),
      api.incidentEvents(id, new URLSearchParams({ offset: String(offset), limit: String(SIZE) }), controller.signal),
    ]).then(([detail, timeline]) => {
      setRow(detail)
      setEvents(timeline)
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [id, offset, revision, reload])

  useEffect(() => {
    if (busy || (!analysisPending && (!jiraMode || jiraMode === 'disabled'))) return
    const timer = window.setInterval(() => setReload((value) => value + 1), 3000)
    return () => window.clearInterval(timer)
  }, [jiraMode, analysisPending, busy])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!action || !row) return
    const data = new FormData(event.currentTarget)
    const until = data.get('until')?.toString()
    setBusy(true)
    setActionError(null)
    try {
      const updated = await api.actOnIncident(id, {
        action, expected_version: row.version,
        reason: data.get('reason')?.toString() || undefined,
        evidence_reference: data.get('evidence_reference')?.toString() || undefined,
        until: until ? new Date(until).toISOString() : undefined,
      }, csrf)
      setRow(updated)
      setAction('')
      setOffset(0)
      setReload((value) => value + 1)
    } catch (failure) {
      setActionError(failure)
      setReload((value) => value + 1)
    } finally {
      setBusy(false)
    }
  }

  async function jiraCommand(issue?: string) {
    if (!row || busy) return
    setBusy(true)
    setJiraError(null)
    setJiraMessage('')
    try {
      if (issue) await api.linkJira(id, row.version, issue, csrf)
      else await api.retryJira(id, row.version, csrf)
      setLinking(false)
      setJiraMessage(issue ? 'Jira link verification queued.' : 'Jira retry queued.')
    } catch (failure) {
      setJiraError(failure)
    } finally {
      setBusy(false)
      setReload((value) => value + 1)
    }
  }

  const available = Object.keys(actionLabels) as IncidentAction['action'][]
  return <>
    <a className="text-link" href="/#incidents">Back to incidents</a>
    {error !== null && <div className="panel"><ErrorNotice error={error} />
      <Button variant="outline" onClick={() => setReload(reload + 1)}>Retry</Button>
    </div>}
    {!row && error === null && <Loading label="Loading incident…" />}
    {row && <>
      <div className="page-heading"><h1>{row.sku ?? row.account.name} · {ruleLabels[row.rule_type]}</h1></div>
      <section className="panel" aria-label="Incident status">
        <dl>
          <div><dt>Business status</dt><dd data-testid="business-state">{reasonLabel(row.business_state)}</dd></div>
          <div><dt>Workflow</dt><dd data-testid="workflow-state">{reasonLabel(row.workflow_state)}</dd></div>
          <div><dt>Severity</dt><dd><span className={`risk-chip risk-${row.severity.toLowerCase()}`}>{reasonLabel(row.severity)}</span></dd></div>
          <div><dt>Account</dt><dd>{row.account.name}</dd></div>
          <div><dt>Episode</dt><dd>{row.episode_no}</dd></div>
          <div><dt>First seen</dt><dd>{utcTime(row.first_seen_at)}</dd></div>
          {row.suppress_until && <div><dt>Suppressed until</dt><dd>{utcTime(row.suppress_until)}</dd></div>}
          {row.resolved_at && <div><dt>Resolved at</dt><dd>{utcTime(row.resolved_at)}</dd></div>}
          {row.impact_amount != null && row.currency && <div>
            <dt>{row.impact_period === 'ONE_TIME'
              ? `${reasonLabel(row.impact_kind ?? 'impact')} (one-time)`
              : `Estimated ${reasonLabel(row.impact_kind ?? 'impact')} (daily)`}</dt>
            <dd>{new Intl.NumberFormat('en', {
              style: 'currency', currency: row.currency, currencyDisplay: 'code',
            }).format(Number(row.impact_amount))}</dd>
          </div>}
        </dl>
        {row.quality_warning && <p role="status">The latest data cannot confirm whether the condition recovered.</p>}
      </section>
      {row.jira && <section className="panel" aria-label="Jira delivery">
        <h2>Jira</h2>
        <dl>
          <div><dt>Mode</dt><dd>{reasonLabel(row.jira.mode)}</dd></div>
          <div><dt>Delivery</dt><dd>{reasonLabel(row.jira.state)}</dd></div>
          {row.jira.issue_key && <div><dt>Issue</dt><dd>
            {row.jira.issue_url && row.jira.mode === 'live'
              ? <a className="text-link" href={row.jira.issue_url} rel="noreferrer" target="_blank">{row.jira.issue_key}</a>
              : <span>{row.jira.issue_key}</span>}
          </dd></div>}
          {row.jira.status && <div><dt>Jira status</dt><dd data-testid="jira-status">{row.jira.status}</dd></div>}
        </dl>
        {row.jira.mismatch && <p role="status">Jira status differs from the business incident status.</p>}
        {row.jira.last_error && <p role="alert">{reasonLabel(row.jira.last_error)}</p>}
        {jiraError !== null && <ErrorNotice error={jiraError} />}
        {jiraMessage && <p role="status">{jiraMessage}</p>}
        <div className="sim-actions">
          {row.jira.can_retry && <Button variant="outline" disabled={busy} onClick={() => void jiraCommand()}>
            {row.jira.state === 'UNKNOWN_REMOTE' ? 'Reconcile with Jira' : 'Retry Jira'}
          </Button>}
          {row.jira.can_link && <Button variant="outline" disabled={busy} aria-expanded={linking}
            onClick={() => setLinking(!linking)}>{linking ? 'Cancel linking' : 'Link a Jira issue'}</Button>}
        </div>
        {linking && <form className="filters" onSubmit={(event) => {
          event.preventDefault()
          const issue = String(new FormData(event.currentTarget).get('issue_key')).trim().toUpperCase()
          if (issue) void jiraCommand(issue)
        }}>
          <label>Jira issue key<input name="issue_key" required maxLength={64} /></label>
          <Button type="submit" disabled={busy}>Verify Jira link</Button>
        </form>}
        {linking && row.jira.correlation_label && <p>Required Jira label <code>{row.jira.correlation_label}</code></p>}
      </section>}
      {row.business_state === 'ACTIVE' && <section className="panel">
        <h2>Workflow actions</h2>
        {actionError !== null && <ErrorNotice error={actionError} />}
        <form className="filters" onSubmit={submit}>
          <label>Action<select value={action} onChange={(event) => setAction(event.target.value as typeof action)} disabled={busy} required>
            <option value="">Select action</option>
            {available.filter((value) => value !== 'UNSNOOZE' || row.workflow_state === 'SNOOZED')
              .filter((value) => value !== 'RECONCILE' || ['FEE_VARIANCE', 'SLA_PENALTY'].includes(row.rule_type))
              .filter((value) => value !== 'CLOSE_WORKFLOW' || row.workflow_state !== 'DONE')
              .map((value) => <option key={value} value={value}>{actionLabels[value]}</option>)}
          </select></label>
          {(action === 'SNOOZE' || action === 'DISMISS') && <label>Until (local time)
            <input type="datetime-local" name="until" required={action === 'SNOOZE'} />
          </label>}
          {(action === 'DISMISS' || action === 'CLOSE_WORKFLOW' || action === 'RECONCILE') && <label>Reason
            <input name="reason" required maxLength={1000} />
          </label>}
          {action === 'RECONCILE' && <label>Evidence reference
            <input name="evidence_reference" required maxLength={120} pattern="[A-Za-z0-9_.:\\-]+" />
          </label>}
          <Button type="submit" disabled={!action || busy}>Apply action</Button>
        </form>
        {action === 'CLOSE_WORKFLOW' && <p>The business incident stays active until recovery is confirmed.</p>}
      </section>}
      <Evidence row={row} />
      {row.ai && <IncidentAnalysis analysis={row.ai} />}
      {events && <section className="panel" aria-label="Incident timeline">
        <h2>Timeline</h2>
        <ol className="incident-timeline">{events.items.map((event) => <li key={event.id}>
          <strong>{reasonLabel(event.type)}</strong> · {utcTime(event.occurred_at)} · {reasonLabel(event.actor)}
          {typeof event.evidence.reason === 'string' && <p>{event.evidence.reason}</p>}
        </li>)}</ol>
        {pagination(offset, events.total, setOffset)}
      </section>}
    </>}
  </>
}

export function Incidents({ id, csrf, revision }: { id?: string; csrf: string; revision: number }) {
  return id ? <IncidentDetail id={id} csrf={csrf} revision={revision} /> : <IncidentList revision={revision} />
}
