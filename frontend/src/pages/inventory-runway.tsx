import { useEffect, useRef, useState, type FormEvent } from 'react'
import { X } from 'lucide-react'
import {
  CartesianGrid, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { api, type Account, type Forecast, type RunwayItem } from '@/api/client'
import { EmptyNotice, ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { qualityLabel, quantity, reasonLabel, riskLabels, utcTime } from '@/lib/inventory'

const SIZE = 20
type RunwayPage = Awaited<ReturnType<typeof api.runway>>

function estimatedMoney(value: string, currency: string) {
  return new Intl.NumberFormat('en', { style: 'currency', currency, currencyDisplay: 'code' })
    .format(Number(value))
}

function ForecastDrawer({ item, revision, close }: { item: RunwayItem; revision: number; close: () => void }) {
  const modal = useRef<HTMLDialogElement>(null)
  const [forecast, setForecast] = useState<Forecast | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const dialog = modal.current
    dialog?.showModal()
    return () => { dialog?.close() }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    void api.forecast(item.listing_id, controller.signal).then(setForecast).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [item.listing_id, revision])
  const evidence = forecast?.evidence
  const points = forecast?.curve.map(({ day, closing_qty, receipts }) => ({
    day, stock: Number(closing_qty), receipts,
  })) ?? []
  return <dialog className="forecast-drawer" ref={modal} aria-labelledby="forecast-title"
    onCancel={(event) => { event.preventDefault(); close() }}>
    <div className="drawer-heading">
      <div><h2 id="forecast-title">{item.sku} forecast</h2><p>{item.title} · {item.warehouse}</p></div>
      <Button variant="outline" onClick={close} aria-label="Close forecast"><X size={18} aria-hidden="true" /></Button>
    </div>
    {error !== null && <ErrorNotice error={error} />}
    {!forecast && error === null && <Loading label="Loading forecast…" />}
    {forecast && evidence && <>
      <div className="drawer-stats">
        <dl><div><dt>Risk</dt><dd className={`risk-chip risk-${forecast.listing.risk.toLowerCase()}`}>
          {riskLabels[forecast.listing.risk]}</dd></div>
          <div><dt>First shortage</dt><dd>{forecast.listing.shortage === null ? 'N/A' : `Day ${forecast.listing.shortage}`}</dd></div>
          <div><dt>Recommendation</dt><dd>{forecast.listing.reorder === null
            ? 'N/A' : `${quantity(forecast.listing.reorder)} units`}</dd></div>
          <div><dt>Expedite</dt><dd>{forecast.listing.expedite === null ? 'N/A' : forecast.listing.expedite ? 'Required' : 'No'}</dd></div>
          <div><dt>Demand confidence</dt><dd>{reasonLabel(evidence.confidence)}</dd></div>
          <div><dt>As of</dt><dd>{utcTime(evidence.as_of)}</dd></div>
          {forecast.listing.incident && <div><dt>Incident</dt>
            <dd><a className="text-link" href={`/incidents/${forecast.listing.incident.id}`}>View incident</a></dd>
          </div>}
        </dl>
      </div>
      {points.length ? <>
        <h3>Projected closing stock</h3>
        <div className="forecast-chart" role="img" aria-label="Projected closing stock by day with confirmed receipt markers">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={points} margin={{ top: 10, right: 12, bottom: 8, left: 0 }}>
              <CartesianGrid stroke="#dce6e9" vertical={false} />
              <XAxis dataKey="day" type="number" domain={[0, 90]} tickCount={7} />
              <YAxis width={52} />
              <Tooltip formatter={(value) => quantity(typeof value === 'number' || typeof value === 'string' ? value : null)} />
              <Line dataKey="stock" name="Closing stock" stroke="#146963" strokeWidth={2.5}
                dot={false} isAnimationActive={false} />
              {forecast.listing.shortage !== null && <ReferenceLine
                x={forecast.listing.shortage} stroke="#a1463e" strokeDasharray="4 4" />}
              {points.filter((point) => point.receipts > 0).map((point) =>
                <ReferenceDot key={point.day} x={point.day} y={point.stock} r={5} fill="#8a580d" />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <details><summary>Daily forecast values</summary>
          <div className="table-scroll" role="region" aria-label="Daily forecast values" tabIndex={0}>
            <table><thead><tr><th>Day</th><th>Date</th><th>Receipts</th><th>Closing</th><th>Unmet</th></tr></thead>
              <tbody>{forecast.curve.map((point) => <tr key={point.day}>
                <td>{point.day}</td><td>{point.date}</td><td>{point.receipts}</td>
                <td>{quantity(point.closing_qty)}</td><td>{quantity(point.unmet_qty)}</td>
              </tr>)}</tbody></table>
          </div>
        </details>
      </> : <EmptyNotice message="A fresh stock snapshot and sufficient eligible demand are required for a forecast." />}
      {forecast.receipts.length > 0 && <section>
        <h3>Inbound receipts</h3>
        <ul>{forecast.receipts.map((receipt) =>
          <li key={receipt.shipment_id}>{receipt.date ?? 'ETA unknown'} · {receipt.quantity} units
            {receipt.reason ? ` · ${reasonLabel(receipt.reason)}` : ' · included'}</li>)}</ul>
      </section>}
      <section><h3>Forecast evidence</h3>
        <dl>
          <div><dt>Closed dates through</dt><dd>{evidence.closed_through} · {evidence.timezone}</dd></div>
          <div><dt>Eligible days</dt><dd>{evidence.eligible_days_7}/7 · {evidence.eligible_days_30}/30</dd></div>
          <div><dt>Quality</dt><dd>{qualityLabel(forecast.listing.quality)}</dd></div>
          {forecast.revenue_at_risk != null && <div><dt>Estimated revenue at risk</dt>
            <dd>{estimatedMoney(forecast.revenue_at_risk, forecast.currency)}</dd></div>}
          {forecast.contribution_at_risk != null && <div><dt>Estimated contribution at risk</dt>
            <dd>{estimatedMoney(forecast.contribution_at_risk, forecast.currency)}</dd></div>}
        </dl>
        {forecast.listing.quality.reasons.length > 0 && <ul className="capabilities" aria-label="Quality reasons">
          {forecast.listing.quality.reasons.map((reason) => <li key={reason}>{reasonLabel(reason)}</li>)}
        </ul>}
        <ul className="forecast-assumptions">{evidence.assumptions.map((assumption) => <li key={assumption}>{assumption}</li>)}</ul>
      </section>
    </>}
  </dialog>
}

export function InventoryRunway({ revision }: { revision: number }) {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [page, setPage] = useState<RunwayPage | null>(null)
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [retry, setRetry] = useState(0)
  const [selected, setSelected] = useState<RunwayItem | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void api.accounts(controller.signal).then(setAccounts).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [retry])
  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError(null)
    void api.runway(new URLSearchParams({ ...filters, offset: String(offset), limit: String(SIZE) }),
      controller.signal).then(setPage).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [filters, offset, revision, retry])

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setFilters(Object.fromEntries([...values].flatMap(([key, value]) => {
      const clean = String(value).trim()
      return clean ? [[key, clean]] : []
    })))
    setOffset(0)
  }

  return <>
    <div className="page-heading"><h1>Inventory Runway</h1></div>
    <form className="panel filters" onSubmit={apply}>
      <label>Account<select name="account_id"><option value="">All accounts</option>
        {accounts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <label>Risk<select name="risk"><option value="">All risks</option>
        {Object.entries(riskLabels).map(([risk, label]) => <option key={risk} value={risk}>{label}</option>)}
      </select></label>
      <label>Priority<select name="priority"><option value="">All priorities</option>
        <option value="true">High</option><option value="false">Standard</option>
      </select></label>
      <label>Search SKU or title<input name="q" type="search" maxLength={120} /></label>
      <Button type="submit" disabled={busy}>Search</Button>
    </form>
    {busy && <Loading label="Loading inventory runway…" />}
    {error !== null && <div className="panel"><ErrorNotice error={error} />
      <Button variant="outline" onClick={() => setRetry((value) => value + 1)}>Retry</Button></div>}
    {page && <section className="panel" aria-label="Inventory results">
      {!page.items.length ? <EmptyNotice message="No inventory forecasts match these filters." /> :
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Inventory runway table">
          <table className="runway-table"><thead><tr><th>SKU</th><th>Account</th><th>Stock</th>
            <th>Units/day</th><th>Days of supply</th><th>First shortage</th><th>Lead (days)</th>
            <th>Reorder</th><th>Risk</th><th>Quality</th><th>Incident</th></tr>
          </thead><tbody>{page.items.map((row) => <tr key={row.listing_id}>
            <td><button type="button" className="table-link" onClick={() => setSelected(row)}>
              {row.sku}</button><div className="row-note">{row.warehouse}</div></td>
            <td>{row.account.name}</td><td>{quantity(row.stock)}</td><td>{quantity(row.velocity)}</td>
            <td>{quantity(row.dos)}</td><td>{row.shortage === null ? 'N/A' : `Day ${row.shortage}`}</td>
            <td>{row.lead}</td><td>{quantity(row.reorder)}{row.expedite && <div className="row-note">Expedite</div>}</td>
            <td><span className={`risk-chip risk-${row.risk.toLowerCase()}`}>{riskLabels[row.risk]}</span></td>
            <td>{qualityLabel(row.quality)}</td>
            <td>{row.incident
              ? <><a className="text-link" href={`/incidents/${row.incident.id}`}>View incident</a>
                {row.incident.jira_key && <div className="row-note">{row.incident.jira_key} · {row.incident.jira_status}</div>}
                {!row.incident.jira_key && row.incident.jira_delivery && row.incident.jira_delivery !== 'NOT_CONFIGURED' &&
                  <div className="row-note">Jira · {reasonLabel(row.incident.jira_delivery)}</div>}
              </>
              : '—'}</td>
          </tr>)}</tbody></table>
        </div>}
      <div className="pagination">
        <span>{page.total} {page.total === 1 ? 'listing' : 'listings'}</span>
        <Button variant="outline" disabled={busy || offset === 0} onClick={() => setOffset(Math.max(0, offset - SIZE))}>Previous</Button>
        <Button variant="outline" disabled={busy || offset + SIZE >= page.total} onClick={() => setOffset(offset + SIZE)}>Next</Button>
      </div>
    </section>}
    {selected && <ForecastDrawer key={selected.listing_id} item={selected} revision={revision} close={() => setSelected(null)} />}
  </>
}

