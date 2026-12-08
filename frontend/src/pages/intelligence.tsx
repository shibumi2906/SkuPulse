import { useEffect, useState } from 'react'
import { api, type AiHealth, type Analysis, type Digest } from '@/api/client'
import { ErrorNotice, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { reasonLabel, utcTime } from '@/lib/inventory'

const providerLabels = { mock: 'Deterministic mock', openai: 'OpenAI', gemini: 'Gemini' }

export function IncidentAnalysis({ analysis }: { analysis: Analysis }) {
  const [notice, setNotice] = useState('')
  const output = analysis.output
  const draft = output?.draft

  async function copyDraft() {
    if (!draft) return
    try {
      await navigator.clipboard.writeText(`${draft.subject}\n\n${draft.body}`)
      setNotice('Draft copied.')
    } catch {
      setNotice('Clipboard unavailable. Select the draft text to copy it.')
    }
  }

  return <section className="panel" aria-label="AI analysis">
    <h2>AI analysis</h2>
    <p>{providerLabels[analysis.provider]} · {reasonLabel(analysis.status)}
      {analysis.completed_at && <> · {utcTime(analysis.completed_at)}</>}</p>
    {analysis.status === 'PENDING' && <p role="status">Preparing analysis…</p>}
    {analysis.status === 'FAILED' && <p role="status">Analysis unavailable.</p>}
    {analysis.status === 'FALLBACK' && <p role="status">
      {providerLabels[analysis.requested_provider]} unavailable. Showing deterministic fallback.
    </p>}
    {!analysis.current_evidence && <p>Based on an earlier evidence snapshot.</p>}
    {output && <>
      <h3>Facts</h3>
      <ul>{output.facts.map((fact) => <li key={fact.evidence_id}>{fact.explanation}</li>)}</ul>
      {output.hypotheses.length > 0 && <>
        <h3>Hypotheses</h3>
        <ul>{output.hypotheses.map((item, index) => <li key={index}>
          {item.description} · {reasonLabel(item.confidence)} confidence
          {item.missing_data.length > 0 && <> · Verify {item.missing_data.join(', ').toLowerCase()}</>}
        </li>)}</ul>
      </>}
      <h3>Recommended actions</h3>
      <ul>{output.recommended_actions.map((item, index) => <li key={index}>{item.explanation}</li>)}</ul>
      {output.limitations.length > 0 && <details>
        <summary>Limitations</summary>
        <ul>{output.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
      </details>}
      {draft && <section className="ai-draft">
        <h3>{draft.kind === 'PO_REQUEST' ? 'Replenishment draft' : 'Fee dispute draft'}</h3>
        <strong>{draft.subject}</strong>
        <p>{draft.body}</p>
        <Button type="button" variant="outline" onClick={() => void copyDraft()}>Copy draft</Button>
        {notice && <p role="status">{notice}</p>}
      </section>}
    </>}
  </section>
}

export function DailyBrief({ revision }: { revision: number }) {
  const [digest, setDigest] = useState<Digest | null | undefined>(undefined)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const request = new AbortController()
    setError(null)
    void api.digest(request.signal).then(setDigest).catch((failure) => {
      if (!request.signal.aborted) setError(failure)
    })
    return () => request.abort()
  }, [revision])
  return <section className="panel daily-brief" aria-label="Daily brief">
    <h2>Daily brief</h2>
    {error !== null && <ErrorNotice error={error} />}
    {digest === undefined && error === null && <Loading label="Loading daily brief…" />}
    {digest === null && <p>Refresh inventory to generate the first brief.</p>}
    {digest && <>
      <p className="row-note">{utcTime(digest.as_of)} · Coverage {
        digest.quality.coverage_percent === null ? 'unavailable' : `${digest.quality.coverage_percent}%`
      }</p>
      {digest.message && <p>{digest.message}</p>}
      {digest.entries.length > 0 && <ul>
        {digest.entries.map((item) => <li key={item.incident_id}>
          <a className="text-link" href={`/incidents/${item.incident_id}`}>{item.headline}</a>
          <p>{item.explanation} {item.recommended_action}</p>
        </li>)}
      </ul>}
    </>}
  </section>
}

export function AiProviderHealth() {
  const [info, setInfo] = useState<AiHealth | null>(null)
  const [reload, setReload] = useState(0)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const request = new AbortController()
    setError(null)
    void api.aiHealth(request.signal).then(setInfo).catch((failure) => {
      if (!request.signal.aborted) setError(failure)
    })
    return () => request.abort()
  }, [reload])
  return <section className="panel">
    <div className="section-heading"><h2>AI provider</h2>
      <Button variant="outline" onClick={() => setReload((value) => value + 1)}>Refresh AI health</Button>
    </div>
    {error !== null && <ErrorNotice error={error} />}
    {info && <dl>
      <div><dt>Provider</dt><dd>{providerLabels[info.provider]}</dd></div>
      {info.model && <div><dt>Model</dt><dd>{info.model}</dd></div>}
      <div><dt>Pending analyses</dt><dd>{info.pending}</dd></div>
      <div><dt>Fallback analyses</dt><dd>{info.fallbacks}</dd></div>
      <div><dt>Failed analyses</dt><dd>{info.failed}</dd></div>
      {info.last_error && <div><dt>Latest analysis error</dt><dd>{reasonLabel(info.last_error)}</dd></div>}
    </dl>}
  </section>
}
