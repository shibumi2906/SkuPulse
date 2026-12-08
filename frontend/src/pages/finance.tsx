import {
  CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import type { Overview } from '@/api/client'
import { EmptyNotice } from '@/components/feedback'

const labels = {
  net_revenue: 'Net revenue',
  ad_spend: 'Ad spend',
  contribution_profit: 'Contribution profit',
} as const
const palette = ['#2b74d4', '#aa5c10', '#1b816e']
const exposureLabels: Record<string, string> = {
  REVENUE_AT_RISK: 'Revenue at risk per day',
  EXCESS_AD_SPEND: 'Estimated excess ad spend per day',
  ACTUAL_CHARGE_VARIANCE: 'Actual charge variance (one-time)',
  CONFIRMED_CHARGE: 'Confirmed charge (one-time)',
}
const reasonLabels: Record<string, string> = {
  MISSING_INPUT: 'Missing inputs',
  MISSING_FX: 'Missing exchange rates',
  ZERO_DENOMINATOR: 'Denominator is zero or negative',
}

export function Finance({ finance, exposure }: Pick<Overview, 'finance' | 'exposure'>) {
  const money = new Intl.NumberFormat('en', { style: 'currency', currency: finance.currency })
  const format = (value: string | number | null) => value === null ? 'N/A' : money.format(Number(value))
  const percentFormat = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 2 })
  const percent = (value: string | null) => value === null ? 'N/A' : percentFormat.format(Number(value) / 100)
  const fraction = (value: string | null) => value === null ? 'N/A' : percentFormat.format(Number(value))
  const cards = [
    { title: labels.net_revenue, metric: finance.totals.net_revenue, display: format },
    { title: 'TACoS', metric: finance.totals.tacos_pct, display: percent },
    { title: labels.contribution_profit, metric: finance.totals.contribution_profit, display: format },
  ]
  const series = finance.series.map((row) => ({
    business_date: row.business_date,
    ...Object.fromEntries(Object.keys(labels).map((key) => {
      const value = row[key as keyof typeof labels].value
      return [key, value === null ? null : Number(value)]
    })),
  }))
  return <>
    <div className="cards inventory-cards">
      {cards.map(({ title, metric, display }) => <section className="panel" key={title}>
        <h2>{title}</h2>
        <p className="inventory-value">{display(metric.value)}</p>
        {metric.reason && <p className="row-note">{reasonLabels[metric.reason]}</p>}
        <p className="row-note">{metric.available} of {metric.expected} listing days covered</p>
      </section>)}
    </div>
    <section className="panel" aria-labelledby="finance-heading">
      <h2 id="finance-heading">Financial performance ({finance.currency})</h2>
      <p className="row-note">Coverage: {finance.status.toLowerCase()}. Dates are local to each account and grouped by calendar date.</p>
      <details>
        <summary>Additional metrics</summary>
        <dl>{([
          ['Ad spend', finance.totals.ad_spend, format],
          ['Attributed ad revenue', finance.totals.ad_revenue, format],
          ['Contribution margin', finance.totals.contribution_margin_pct, percent],
          ['ROAS', finance.totals.roas, (value: string | null) => value === null ? 'N/A' : `${Number(value).toFixed(2)}×`],
          ['ACoS', finance.totals.acos_pct, percent],
          ['Conversion', finance.totals.conversion, fraction],
          ['Returns rate (period ratio)', finance.totals.returns_rate, fraction],
        ] as const).map(([label, metric, display]) => <div key={label}>
          <dt>{label}</dt><dd>{display(metric.value)}
            {metric.reason && <span className="row-note"> · {reasonLabels[metric.reason]}</span>}</dd>
        </div>)}</dl>
      </details>
      {Object.entries(finance.excluded_fx).map(([currency, count]) =>
        <p className="row-note" key={currency}>{count} {currency} listing days excluded due to missing exchange rates.</p>)}
      {series.length === 0 ? <EmptyNotice message="Run a refresh to calculate financial performance." /> : <>
        <div className="finance-chart">
          <ResponsiveContainer width="100%" height={265}>
            <LineChart data={series} accessibilityLayer>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="business_date" tickFormatter={(day: string) => day.slice(5)} minTickGap={22} />
              <YAxis width={72} tickFormatter={(value: number) => new Intl.NumberFormat('en', { notation: 'compact' }).format(value)} />
              <Tooltip formatter={(value) => typeof value === 'number' ? format(value) : 'N/A'} />
              <Legend />
              {Object.entries(labels).map(([key, title], index) =>
                <Line key={key} dataKey={key} name={title} stroke={palette[index]} strokeWidth={2}
                  dot={false} connectNulls={false} isAnimationActive={false} />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
        <details>
          <summary>Daily financial data</summary>
          <div className="table-scroll"><table>
            <thead><tr><th scope="col">Business date</th>
              {Object.values(labels).map((label) => <th scope="col" key={label}>{label}</th>)}
            </tr></thead>
            <tbody>{finance.series.map((row) => <tr key={row.business_date}>
              <th scope="row">{row.business_date}</th>
              {Object.keys(labels).map((key) => <td key={key}>{format(row[key as keyof typeof labels].value)}</td>)}
            </tr>)}</tbody>
          </table></div>
        </details>
      </>}
    </section>
    {exposure.length > 0 && <section className="panel">
      <h2>Active incident exposure</h2>
      <dl>{exposure.map((item) => <div key={item.kind}>
        <dt>{exposureLabels[item.kind] ?? item.kind}</dt>
        <dd>{format(item.amount)} · {item.incidents} {item.incidents === 1 ? 'incident' : 'incidents'}
          {item.unavailable > 0 && <span className="row-note"> · {item.unavailable} unavailable</span>}</dd>
      </div>)}</dl>
    </section>}
  </>
}
