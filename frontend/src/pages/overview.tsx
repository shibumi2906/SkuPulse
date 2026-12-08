import { useEffect, useState } from 'react'
import { Activity, ArrowRight, Bell, Clock3, RefreshCw } from 'lucide-react'
import { api, type Account, type Overview as OverviewData } from '@/api/client'
import { EmptyNotice, ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { Finance } from '@/pages/finance'
import { DailyBrief } from '@/pages/intelligence'
import { qualityLabel, utcTime, type InventoryJobs } from '@/lib/inventory'

export function Overview({ demo, jobs }: { demo: boolean; jobs: InventoryJobs }) {
  const [view, setView] = useState<OverviewData | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [confirm, setConfirm] = useState(false)
  const [account, setAccount] = useState('')
  const [currency, setCurrency] = useState('')
  const [days, setDays] = useState('7')
  const [accounts, setAccounts] = useState<Account[]>([])
  const [accountsError, setAccountsError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const { adopt, revision } = jobs

  useEffect(() => {
    const controller = new AbortController()
    setAccountsError(null)
    void api.accounts(controller.signal).then(setAccounts).catch((failure) => {
      if (!controller.signal.aborted) setAccountsError(failure)
    })
    return () => controller.abort()
  }, [reload])

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    setLoading(true)
    const query = new URLSearchParams()
    if (days !== '7') query.set('days', days)
    if (account) query.set('account_id', account)
    if (currency) query.set('currency', currency)
    void api.overview(controller.signal, query.size ? query : undefined).then((result) => {
      if (controller.signal.aborted) return
      setView(result)
      adopt(result.active_job_id)
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [adopt, revision, reload, account, currency, days])

  return (
    <>
      <div className="page-heading">
        <h1>Overview</h1>
        <Button variant="outline" disabled={jobs.busy} onClick={() => void jobs.start('SYNC')}>
          <RefreshCw size={16} aria-hidden="true" /> Refresh inventory
        </Button>
      </div>
      <div className="overview-filters">
        <label>Account<select value={account} onChange={(event) => setAccount(event.target.value)}>
          <option value="">All accounts</option>
          {accounts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>Currency<select value={currency} onChange={(event) => setCurrency(event.target.value)}>
          <option value="">Workspace currency</option>
          {['USD', 'EUR', 'ILS', 'CAD', 'GBP'].map((item) => <option key={item}>{item}</option>)}
        </select></label>
        <label>Date range<select value={days} onChange={(event) => setDays(event.target.value)}>
          <option value="7">Last 7 closed days</option>
          <option value="30">Last 30 closed days</option>
        </select></label>
      </div>
      {accountsError !== null && <section className="panel"><ErrorNotice error={accountsError} />
        <Button variant="outline" onClick={() => setReload((value) => value + 1)}>Retry accounts</Button></section>}
      {error !== null && <section className="panel"><ErrorNotice error={error} />
        <Button variant="outline" onClick={() => setReload((value) => value + 1)}>Retry</Button></section>}
      {jobs.error !== null && <ErrorNotice error={jobs.error} />}
      {jobs.busy && <div role="status" className="panel progress-panel">
        <span>{jobs.info?.stage.toLowerCase().replaceAll('_', ' ') ?? 'Queued'} · {jobs.info?.progress ?? 0}%</span>
        <progress aria-label="Inventory job progress" value={jobs.info?.progress ?? 0} max={100} />
      </div>}
      {jobs.info?.status === 'FAILED' && <p role="alert" className="feedback feedback-error">
        Inventory update failed. {jobs.info.error?.toLowerCase().replaceAll('_', ' ')}
      </p>}
      {Boolean(jobs.info?.jira_pending) && <p className="row-note">Jira delivery was queued by this refresh.</p>}
      {Boolean(jobs.info?.ai_pending) && <p className="row-note">AI analysis was queued by this refresh.</p>}
      {loading && error === null && <Loading label="Loading overview…" />}
      {view && <>
        {view.finance && <Finance finance={view.finance} exposure={view.exposure} />}
        <div className="cards inventory-cards">
          <section className="panel">
            <Activity className="panel-icon" aria-hidden="true" />
            <h2>At-risk SKUs</h2>
            <p className="inventory-value">{view.at_risk_skus}</p>
            <p className="risk-breakdown">{view.critical} critical · {view.warning} warning</p>
            <a className="text-link" href="#inventory">Open Inventory Runway <ArrowRight size={15} aria-hidden="true" /></a>
          </section>
          <section className="panel">
            <Bell className="panel-icon" aria-hidden="true" />
            <h2>Active incidents</h2>
            <p className="inventory-value">{view.active_incidents}</p>
            <a className="text-link" href="#incidents">Open incidents <ArrowRight size={15} aria-hidden="true" /></a>
          </section>
          <section className="panel">
            <Clock3 className="panel-icon" aria-hidden="true" />
            <h2>Data quality</h2>
            <p className="inventory-value">{qualityLabel(view.quality)}</p>
            <dl>
              <div><dt>Last forecast</dt><dd>{utcTime(view.as_of)}</dd></div>
              <div><dt>Listings with unknown risk</dt><dd>{view.unknown}</dd></div>
              {view.data_stale > 0 && <div><dt>Stale datasets</dt><dd>{view.data_stale}</dd></div>}
            </dl>
          </section>
        </div>
        {!view.listings && !jobs.busy && <EmptyNotice message="Run an inventory refresh to calculate forecasts." />}
      </>}
      <DailyBrief revision={revision} />
      {demo && <section className="panel simulator-panel">
        <h2>Crisis Simulator</h2>
        <div className="sim-actions">
          <Button disabled={jobs.busy} onClick={() => void jobs.start('FLASH_SALE')}>Flash sale</Button>
          <Button variant="outline" disabled={jobs.busy} onClick={() => void jobs.start('RESTOCK')}>Restock</Button>
          <Button variant="outline" disabled={jobs.busy} onClick={() => void jobs.start('AD_BURN')}>Ad burn</Button>
          <Button variant="outline" disabled={jobs.busy} onClick={() => void jobs.start('FEE_AND_OFFER')}>Fee and offer</Button>
          <Button variant="outline" disabled={jobs.busy || confirm} onClick={() => setConfirm(true)}>Reset demo</Button>
        </div>
        {confirm && <div className="reset-confirm" role="group" aria-label="Reset confirmation">
          <p>Restore the demo clock and scenario data?</p>
          <Button disabled={jobs.busy} onClick={() => { setConfirm(false); void jobs.start('RESET') }}>
            Confirm reset
          </Button>
          <Button variant="outline" onClick={() => setConfirm(false)}>Cancel</Button>
        </div>}
      </section>}
    </>
  )
}

