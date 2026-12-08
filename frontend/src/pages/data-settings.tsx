import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import {
  api, ApiError, type Account, type AccountInput, type Dataset, type HistoryPage,
  type ImportReport, type RowError, type Workspace,
} from '@/api/client'
import { EmptyNotice, ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'

const DATASETS: { value: Dataset; label: string }[] = [
  { value: 'products', label: 'Products' }, { value: 'listings', label: 'Listings' },
  { value: 'inventory', label: 'Inventory snapshots' }, { value: 'daily_metrics', label: 'Daily metrics' },
  { value: 'inbound', label: 'Inbound shipments' }, { value: 'fees', label: 'Fees' },
  { value: 'fx', label: 'Exchange rates' },
]
const HISTORY_SIZE = 10
const time = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC',
})

function RowErrors({ errors }: { errors: RowError[] }) {
  if (!errors.length) return null
  return (
    <div role="region" aria-label="Validation errors" className="table-scroll" tabIndex={0}>
      <table>
        <thead><tr><th>File</th><th>Row</th><th>Column</th><th>Issue</th></tr></thead>
        <tbody>{errors.map((error, index) => (
          <tr key={index}><td>{error.file}</td><td>{error.row || '—'}</td>
            <td>{error.column || '—'}</td><td>{error.message}</td></tr>
        ))}</tbody>
      </table>
    </div>
  )
}

function Accounts({ accounts, csrf, onCreated }: { accounts: Account[]; csrf: string; onCreated: () => void }) {
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const body: AccountInput = {
      name: String(values.get('name')), channel: 'CSV',
      external_account_id: String(values.get('external_account_id')),
      marketplace_code: String(values.get('marketplace_code')),
      timezone: String(values.get('timezone')), currency: String(values.get('currency')),
    }
    setBusy(true)
    setError(null)
    try {
      await api.createAccount(body, csrf)
      setAdding(false)
      onCreated()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel">
      <div className="section-heading"><h2>Accounts</h2>
        <Button variant="outline" aria-expanded={adding} onClick={() => {
          setError(null)
          setAdding(!adding)
        }} disabled={busy}>{adding ? 'Cancel' : 'Add CSV account'}</Button>
      </div>
      {adding && <form onSubmit={add} className="account-form">
        <label>Account name<input name="name" maxLength={120} required /></label>
        <label>External account ID<input name="external_account_id" maxLength={120} required /></label>
        <label>Marketplace code<input name="marketplace_code" maxLength={24} required /></label>
        <label>IANA timezone<input name="timezone" defaultValue="UTC" maxLength={64} required /></label>
        <label>Account currency<input name="currency" defaultValue="USD" pattern="[A-Z]{3}"
          maxLength={3} required /></label>
        <Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Create account'}</Button>
      </form>}
      {error !== null && <ErrorNotice error={error} />}
      {accounts.length === 0 && <EmptyNotice message="No channel accounts yet." />}
      <div className="account-list">
        {accounts.map((account) => <details key={account.id}>
          <summary>{account.name} <span>{account.channel} · {account.marketplace_code} · {account.currency}</span></summary>
          <dl>
            <div><dt>Timezone</dt><dd>{account.timezone}</dd></div>
            <div><dt>Account ID</dt><dd><code>{account.id}</code></dd></div>
            <div><dt>Enabled</dt><dd>{account.enabled ? 'Yes' : 'No'}</dd></div>
          </dl>
          <ul className="capabilities" aria-label="Account capabilities">
            {Object.entries(account.capabilities).map(([key, supported]) =>
              <li key={key}>{key.replaceAll('_', ' ').toLowerCase()} · {supported ? 'Supported' : 'Unavailable'}</li>)}
          </ul>
          {Object.keys(account.coverage).length > 0 && <ul className="capabilities" aria-label="Latest delivered coverage">
            {DATASETS.map(({ value, label }) => <li key={value}>
              {label} · {account.coverage[value]?.status ?? 'UNKNOWN'}
            </li>)}
          </ul>}
        </details>)}
      </div>
    </section>
  )
}

function Upload({ accounts, csrf, onCommit }: { accounts: Account[]; csrf: string; onCommit: () => void }) {
  const [account, setAccount] = useState('')
  const [dataset, setDataset] = useState<Dataset | ''>('')
  const [file, setFile] = useState<File | null>(null)
  const [report, setReport] = useState<ImportReport | null>(null)
  const [busy, setBusy] = useState<'preview' | 'commit' | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [notice, setNotice] = useState('')

  function reset() {
    setReport(null)
    setError(null)
    setNotice('')
  }

  function uploadBody(): FormData | null {
    if (!account || !file) return null
    const form = new FormData()
    form.set('account_id', account)
    if (dataset) form.set('dataset', dataset)
    form.set('file', file)
    return form
  }

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = uploadBody()
    if (!form) return
    reset()
    setBusy('preview')
    try {
      setReport(await api.previewImport(form, csrf))
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(null)
    }
  }

  async function commit() {
    const form = uploadBody()
    if (!form || !report || report.error_count) return
    form.set('expected_hash', report.content_sha256)
    setError(null)
    setBusy('commit')
    try {
      const result = await api.commitImport(form, csrf)
      setNotice(result.duplicate ? 'This file was already imported.' : 'Import completed.')
      onCommit()
    } catch (failure) {
      setError(failure)
      onCommit()
    } finally {
      setBusy(null)
    }
  }

  const rowErrors = error instanceof ApiError ? error.details.flatMap((item): RowError[] =>
    typeof item.file === 'string' && typeof item.row === 'number' && typeof item.column === 'string'
      && typeof item.message === 'string' && typeof item.code === 'string'
      ? [{ file: item.file, row: item.row, column: item.column, message: item.message, code: item.code }]
      : []) : []

  return (
    <section className="panel">
      <h2>Import data</h2>
      <form onSubmit={preview}>
        <fieldset className="filters" disabled={busy !== null}>
          <label>Import account
            <select value={account} required onChange={(event) => { reset(); setAccount(event.target.value) }}>
              <option value="">Select an account</option>
              {accounts.filter((item) => item.enabled).map((item) =>
                <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </label>
          <label>Dataset
            <select value={dataset} onChange={(event) => { reset(); setDataset(event.target.value as Dataset | '') }}>
              <option value="">ZIP bundle</option>
              {DATASETS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label>Import file<input type="file" accept=".csv,.zip" required
            onChange={(event) => { reset(); setFile(event.target.files?.[0] ?? null) }} /></label>
          <Button type="submit" disabled={!account || !file || busy !== null}>Preview import</Button>
        </fieldset>
      </form>
      {busy && <Loading label={busy === 'preview' ? 'Validating file…' : 'Committing import…'} />}
      {error !== null && <><ErrorNotice error={error} /><RowErrors errors={rowErrors} /></>}
      {notice && <p role="status" className="connected">{notice}</p>}
      {report && <div className="import-preview">
        <p role="status">{report.row_count} {report.row_count === 1 ? 'row' : 'rows'} · {
          report.error_count} {report.error_count === 1 ? 'validation error' : 'validation errors'}</p>
        {!!Object.keys(report.counts).length && <ul className="capabilities" aria-label="Imported row counts">
          {DATASETS.filter(({ value }) => value in report.counts).map(({ value, label }) =>
            <li key={value}>{label} · {report.counts[value]}</li>)}
        </ul>}
        <ul className="import-warnings">{report.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        <RowErrors errors={report.errors} />
        <Button disabled={busy !== null || report.error_count !== 0 || notice !== ''}
          onClick={() => void commit()}>Commit import</Button>
      </div>}
    </section>
  )
}

function WorkspaceSettings({ workspace, csrf, onChanged }: {
  workspace: Workspace; csrf: string; onChanged?: (value: Workspace) => void
}) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setBusy(true)
    setError(null)
    try {
      const updated = await api.updateWorkspace({
        timezone: String(fields.get('timezone')), base_currency: String(fields.get('currency')),
      }, csrf)
      onChanged?.(updated)
      setEditing(false)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <section className="panel">
    <div className="section-heading"><h2>Workspace settings</h2>
      {onChanged && <Button variant="outline" disabled={busy} aria-expanded={editing}
        onClick={() => { setEditing(!editing); setError(null) }}>{editing ? 'Cancel' : 'Edit settings'}</Button>}
    </div>
    {editing ? <form className="filters" onSubmit={save}>
      <label>Timezone<input name="timezone" defaultValue={workspace.timezone} maxLength={64} required /></label>
      <label>Base currency<input name="currency" defaultValue={workspace.base_currency} pattern="[A-Z]{3}" maxLength={3} required /></label>
      <Button type="submit" disabled={busy}>Save settings</Button>
    </form> : <dl>
      <div><dt>Timezone</dt><dd>{workspace.timezone}</dd></div>
      <div><dt>Base currency</dt><dd>{workspace.base_currency}</dd></div>
    </dl>}
    {error !== null && <ErrorNotice error={error} />}
  </section>
}

export function DataSettings({ workspace, csrf, children, onWorkspaceChanged }: {
  workspace: Workspace; csrf: string; children?: ReactNode; onWorkspaceChanged?: (value: Workspace) => void
}) {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [history, setHistory] = useState<HistoryPage | null>(null)
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError(null)
    void Promise.all([api.accounts(controller.signal), api.importHistory(HISTORY_SIZE, offset, controller.signal)])
      .then(([found, page]) => { setAccounts(found); setHistory(page) })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure) })
      .finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [offset, revision])

  function refresh() {
    setOffset(0)
    setRevision((value) => value + 1)
  }

  return (
    <>
      <div className="page-heading"><h1>Data &amp; Settings</h1></div>
      <div className="data-stack">
        <WorkspaceSettings workspace={workspace} csrf={csrf} onChanged={onWorkspaceChanged} />
        {children}
        {busy && <Loading label="Loading accounts and history…" />}
        {error !== null && <div className="panel"><ErrorNotice error={error} />
          <Button variant="outline" onClick={refresh}>Retry</Button></div>}
        <Accounts accounts={accounts} csrf={csrf} onCreated={refresh} />
        <Upload accounts={accounts} csrf={csrf} onCommit={refresh} />
        <section className="panel">
          <h2>Import history</h2>
          {!busy && history?.items.length === 0 && <EmptyNotice message="No imports yet." />}
          {history && history.items.length > 0 && <>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Import history">
              <table>
                <thead><tr><th>Account</th><th>Completed (UTC)</th><th>Status</th>
                  <th>Rows</th><th>Errors</th></tr></thead>
                <tbody>{history.items.map((item) =>
                  <tr key={item.id}><td>{accounts.find((account) => account.id === item.account_id)?.name ?? item.account_id}</td>
                    <td>{time.format(new Date(item.completed_at))}</td>
                    <td>{item.status}</td><td>{item.row_count}</td><td>{item.error_count > 0
                      ? <details><summary>{item.error_count}</summary><RowErrors errors={item.errors} /></details>
                      : 0}</td>
                  </tr>)}</tbody>
              </table>
            </div>
            <div className="pagination">
              <span>{history.total} imports</span>
              <Button variant="outline" disabled={busy || offset === 0}
                onClick={() => setOffset(Math.max(0, offset - HISTORY_SIZE))}>Previous</Button>
              <Button variant="outline" disabled={busy || offset + HISTORY_SIZE >= history.total}
                onClick={() => setOffset(offset + HISTORY_SIZE)}>Next</Button>
            </div>
          </>}
        </section>
      </div>
    </>
  )
}

