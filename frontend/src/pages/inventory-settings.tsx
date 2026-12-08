import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type Rule } from '@/api/client'
import { ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'

const ruleFields = {
  INV_STOCKOUT: [
    ['min_days_7', 'Minimum eligible days in 7', 1, 7],
    ['min_days_30', 'Minimum eligible days in 30', 1, 30],
  ],
  DATA_STALE: [['stale_hours', 'Stale after (hours)', 1]],
  ADS_ACOS: [
    ['relative_pct', 'Minimum relative rise (%)', 0, undefined, 'any'],
    ['points', 'Minimum rise (percentage points)', 0, undefined, 'any'],
    ['min_spend', 'Minimum spend (original currency)', 0, undefined, 'any'],
    ['max_revenue_pct', 'Maximum ad revenue (% of baseline)', 0, undefined, 'any'],
    ['critical_excess', 'Critical excess spend (original currency)', 0, undefined, 'any'],
  ],
  SALES_CONVERSION: [
    ['max_baseline_pct', 'Maximum conversion (% of baseline)', 0, 100, 'any'],
    ['points', 'Minimum drop (percentage points)', 0, undefined, 'any'],
    ['min_sessions', 'Minimum sessions', 1],
  ],
  PRICE_MAP: [],
  OFFER_LOST: [],
  SLA_PENALTY: [],
  FEE_VARIANCE: [
    ['variance_pct', 'Fee variance threshold (%)', 0, undefined, 'any'],
    ['critical_excess', 'Critical charge variance (original currency)', 0, undefined, 'any'],
  ],
  SALES_RETURNS: [
    ['relative_pct', 'Minimum relative rise (%)', 0, undefined, 'any'],
    ['points', 'Minimum rise (percentage points)', 0, undefined, 'any'],
    ['min_units', 'Minimum units sold', 1],
  ],
} as const
const ruleNames = {
  INV_STOCKOUT: 'Stockout risk', DATA_STALE: 'Data freshness', ADS_ACOS: 'ACoS spike',
  SALES_CONVERSION: 'Conversion drop', SALES_RETURNS: 'Returns rate spike',
  PRICE_MAP: 'Advertised price policy', OFFER_LOST: 'Featured offer loss',
  FEE_VARIANCE: 'Fee variance', SLA_PENALTY: 'SLA penalty',
}
const baselineFields = [
  ['min_baseline_days', 'Minimum complete baseline days', 10, 14],
  ['z_score', 'Minimum Z-score magnitude', 0, undefined, 'any'],
] as const

function RuleForm({ rule, csrf, listing, reload }: {
  rule: Rule; csrf: string; listing: string; reload: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const financial = ['ADS_ACOS', 'SALES_CONVERSION', 'SALES_RETURNS'].includes(rule.rule_type)
  const editable = [...ruleFields[rule.rule_type], ...(financial ? baselineFields : [])]
  const inherited = Boolean(listing) && rule.listing_id !== listing

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const params = Object.fromEntries(editable.map(([key, , , , step]) =>
      [key, step === 'any' ? String(fields.get(key)) : Number(fields.get(key))]))
    setBusy(true)
    setSaved(false)
    setError(null)
    try {
      await api.updateRule(rule.rule_type, {
        enabled: fields.has('enabled'), params, expected_version: inherited ? 0 : rule.version,
        listing_id: listing || undefined,
      }, csrf)
      reload()
      setSaved(true)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  const params = rule.params as Record<string, number | string | undefined>
  return <form onSubmit={save} key={rule.version} className="rule-form">
    <h3>{ruleNames[rule.rule_type]}</h3>
    {inherited && <p className="row-note">Using workspace settings.</p>}
    <fieldset className="rule-fields" disabled={busy}>
      <label className="checkbox-field"><input name="enabled" type="checkbox" defaultChecked={rule.enabled} />Enabled</label>
      {editable.map(([key, label, min, max, step]) => <label key={key}>{label}
        <input name={key} type="number" min={min} max={max} step={step} required defaultValue={params[key]} />
      </label>)}
      <Button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save rule'}</Button>
    </fieldset>
    {saved && <p role="status">Rule saved. The next refresh uses this version.</p>}
    {error !== null && <ErrorNotice error={error} />}
    {error instanceof ApiError && error.status === 409 &&
      <Button variant="outline" onClick={reload}>Reload rules</Button>}
  </form>
}

export function InventorySettings({ csrf }: { csrf: string }) {
  const [rules, setRules] = useState<Rule[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [revision, setRevision] = useState(0)
  const [listing, setListing] = useState('')
  const [search, setSearch] = useState('')
  const [matches, setMatches] = useState<{ listing_id: string; sku: string; title: string }[]>([])
  const [listingError, setListingError] = useState<unknown>(null)
  const reload = () => setRevision((value) => value + 1)

  useEffect(() => {
    const controller = new AbortController()
    setError(null)
    void api.rules(controller.signal, listing).then((current) => {
      if (!controller.signal.aborted) setRules(current)
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [revision, listing])

  useEffect(() => {
    if (!search.trim()) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      void api.catalog({ account: '', search: search.trim(), limit: 50, offset: 0 }, controller.signal)
        .then((page) => { if (!controller.signal.aborted) setMatches(page.items) })
        .catch((failure) => { if (!controller.signal.aborted) setListingError(failure) })
    }, 200)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [search])

  return <section className="panel">
    <h2>Inventory rules</h2>
    <div className="overview-filters">
      <label>Find a listing by SKU or title<input type="search" maxLength={120} value={search}
        onChange={(event) => {
          setSearch(event.target.value); setListingError(null); setMatches([])
          if (listing) { setListing(''); setRules(null) }
        }} /></label>
      <label>Rule scope<select value={listing} onChange={(event) => {
        setListing(event.target.value); setRules(null)
      }}>
        <option value="">Workspace defaults</option>
        {matches.map((item) => <option key={item.listing_id} value={item.listing_id}>
          {item.sku} · {item.title}
        </option>)}
      </select></label>
    </div>
    {listingError !== null && <ErrorNotice error={listingError} />}
    {!rules && error === null && <Loading label="Loading inventory rules…" />}
    {error !== null && <><ErrorNotice error={error} /><Button variant="outline" onClick={reload}>Retry</Button></>}
    {rules?.filter((rule) => !listing || rule.rule_type !== 'DATA_STALE').map((rule) =>
      <RuleForm key={rule.rule_type} rule={rule} csrf={csrf} listing={listing} reload={reload} />)}
  </section>
}

