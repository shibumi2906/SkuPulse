import type { components, paths } from './schema'

type Health = paths['/api/v1/health/live']['get']['responses'][200]['content']['application/json']
type Session = paths['/api/v1/auth/session']['get']['responses'][200]['content']['application/json']
type Workspace = paths['/api/v1/settings']['get']['responses'][200]['content']['application/json']
type Login = paths['/api/v1/auth/login']['post']['requestBody']['content']['application/json']

export type { Health, Session, Workspace }
export type Account = components['schemas']['AccountView']
export type AccountInput = components['schemas']['AccountInput']
export type Dataset = components['schemas']['Dataset']
export type ImportReport = components['schemas']['ImportReport']
export type RowError = components['schemas']['RowError']
export type CommitResult = components['schemas']['CommitResult']
export type Overview = components['schemas']['Overview']
export type Risk = components['schemas']['Risk']
export type Quality = components['schemas']['Quality']
export type RunwayItem = components['schemas']['RunwayItem']
export type Forecast = components['schemas']['ForecastView']
export type JobView = components['schemas']['JobView']
export type JobAccepted = components['schemas']['JobAccepted']
export type Rule = components['schemas']['RulesView']
export type RuleUpdate = components['schemas']['RuleUpdate']
export type WorkspacePatch = components['schemas']['WorkspacePatch']
export type IncidentDetail = components['schemas']['IncidentDetail']
export type IncidentAction = components['schemas']['ActionInput']
export type JiraHealth = components['schemas']['JiraHealth']
export type Analysis = components['schemas']['AnalysisView']
export type Digest = components['schemas']['DigestView']
export type AiHealth = components['schemas']['AiHealth']
type IncidentPage = paths['/api/v1/incidents']['get']['responses'][200]['content']['application/json']
type EventPage = paths['/api/v1/incidents/{incident_id}/events']['get']['responses'][200]['content']['application/json']
export type JobAction = 'SYNC' | 'FLASH_SALE' | 'RESTOCK' | 'AD_BURN' | 'FEE_AND_OFFER' | 'RESET'
type RunwayPage = paths['/api/v1/inventory/runway']['get']['responses'][200]['content']['application/json']
export type HistoryPage = paths['/api/v1/imports']['get']['responses'][200]['content']['application/json']
export type CatalogPage = paths['/api/v1/catalog/listings']['get']['responses'][200]['content']['application/json']
type AccountPage = paths['/api/v1/accounts']['get']['responses'][200]['content']['application/json']

export class ApiError extends Error {
  readonly status: number
  readonly requestId: string | null
  readonly details: Record<string, unknown>[]

  constructor(status: number, message: string, requestId: string | null = null, details: Record<string, unknown>[] = []) {
    super(message)
    this.status = status
    this.requestId = requestId
    this.details = details
  }
}

async function request<T>(path: keyof paths, options?: RequestInit, query?: URLSearchParams, parameter?: string): Promise<T> {
  let response: Response
  try {
    const url = parameter ? path.replace(/\{[^}]+\}/, encodeURIComponent(parameter)) : path
    response = await fetch(query ? `${url}?${query}` : url, { credentials: 'same-origin', ...options })
  } catch (error) {
    if (options?.signal?.aborted) throw error
    throw new ApiError(0, 'The service could not be reached.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const message = typeof body?.error?.message === 'string'
      ? body.error.message
      : 'The request could not be completed.'
    const details = Array.isArray(body?.error?.details)
      ? body.error.details.filter((item: unknown) => item !== null && typeof item === 'object') : []
    throw new ApiError(response.status, message, response.headers.get('X-Request-ID'), details)
  }
  return response.status === 204 ? undefined as T : response.json()
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>('/api/v1/health/ready', { signal }),
  session: (signal?: AbortSignal) => request<Session>('/api/v1/auth/session', { signal }),
  login: (body: Login, signal?: AbortSignal) => request<Session>('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  }),
  logout: (csrf: string) => request<void>('/api/v1/auth/logout', {
    method: 'POST',
    headers: { 'X-CSRF-Token': csrf },
  }),
  workspace: (signal?: AbortSignal) => request<Workspace>('/api/v1/settings', { signal }),
  async accounts(signal?: AbortSignal) {
    const items: Account[] = []
    let page: AccountPage
    do {
      page = await request<AccountPage>('/api/v1/accounts', { signal },
        new URLSearchParams({ limit: '200', offset: String(items.length) }))
      items.push(...page.items)
    } while (page.items.length && items.length < page.total)
    return items
  },
  createAccount: (body: AccountInput, csrf: string) => request<Account>('/api/v1/accounts', {
    method: 'POST', body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
  }),
  catalog: ({ account, search, limit, offset }: { account: string; search: string; limit: number; offset: number },
    signal?: AbortSignal) => {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) })
    if (account) query.set('account_id', account)
    if (search) query.set('q', search)
    return request<CatalogPage>('/api/v1/catalog/listings', { signal }, query)
  },
  importHistory: (limit: number, offset: number, signal?: AbortSignal) =>
    request<HistoryPage>('/api/v1/imports', { signal },
      new URLSearchParams({ limit: String(limit), offset: String(offset) })),
  previewImport: (body: FormData, csrf: string) => request<ImportReport>('/api/v1/imports/preview', {
    method: 'POST', body, headers: { 'X-CSRF-Token': csrf },
  }),
  commitImport: (body: FormData, csrf: string) => request<CommitResult>('/api/v1/imports/commit', {
    method: 'POST', body, headers: { 'X-CSRF-Token': csrf },
  }),
  overview: (signal?: AbortSignal, query?: URLSearchParams) =>
    request<Overview>('/api/v1/dashboard/overview', { signal }, query),
  runway: (filters: URLSearchParams, signal?: AbortSignal) =>
    request<RunwayPage>('/api/v1/inventory/runway', { signal }, filters),
  forecast: (listing: string, signal?: AbortSignal) =>
    request<Forecast>('/api/v1/inventory/{listing_id}/forecast', { signal }, undefined, listing),
  incidents: (query: URLSearchParams, signal?: AbortSignal) =>
    request<IncidentPage>('/api/v1/incidents', { signal }, query),
  incident: (id: string, signal?: AbortSignal) =>
    request<IncidentDetail>('/api/v1/incidents/{incident_id}', { signal }, undefined, id),
  incidentEvents: (id: string, query: URLSearchParams, signal?: AbortSignal) =>
    request<EventPage>('/api/v1/incidents/{incident_id}/events', { signal }, query, id),
  actOnIncident: (id: string, body: IncidentAction, csrf: string) =>
    request<IncidentDetail>('/api/v1/incidents/{incident_id}/actions', {
      method: 'POST', body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    }, undefined, id),
  jiraHealth: (signal?: AbortSignal) => request<JiraHealth>('/api/v1/integrations/jira', { signal }),
  aiHealth: (signal?: AbortSignal) => request<AiHealth>('/api/v1/integrations/ai', { signal }),
  digest: (signal?: AbortSignal) => request<Digest | null>('/api/v1/dashboard/digest/latest', { signal }),
  retryJira: (id: string, version: number, csrf: string) =>
    request<components['schemas']['DeliveryAccepted']>('/api/v1/incidents/{incident_id}/jira/retry', {
      method: 'POST', body: JSON.stringify({ expected_version: version }),
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    }, undefined, id),
  linkJira: (id: string, version: number, issue: string, csrf: string) =>
    request<components['schemas']['DeliveryAccepted']>('/api/v1/incidents/{incident_id}/jira/link', {
      method: 'POST', body: JSON.stringify({ expected_version: version, issue_key: issue }),
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    }, undefined, id),
  job: (id: string, signal?: AbortSignal) =>
    request<JobView>('/api/v1/jobs/{job_id}', { signal }, undefined, id),
  startJob(action: JobAction, csrf: string, key: string) {
    const path = action === 'SYNC' ? '/api/v1/sync/run'
      : action === 'RESET' ? '/api/v1/simulator/reset' : '/api/v1/simulator/trigger'
    const body = action === 'SYNC' ? {} : action === 'RESET' ? { confirm: true } : { scenario: action }
    return request<JobAccepted>(path, {
      method: 'POST', body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'Idempotency-Key': key },
    })
  },
  rules: (signal?: AbortSignal, listing?: string) => request<Rule[]>('/api/v1/rules', { signal },
    listing ? new URLSearchParams({ listing_id: listing }) : undefined),
  updateRule: (rule: Rule['rule_type'], body: RuleUpdate, csrf: string) =>
    request<Rule>('/api/v1/rules/{rule_type}', {
      method: 'PUT', body: JSON.stringify(body),
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    }, undefined, rule),
  updateWorkspace: (body: WorkspacePatch, csrf: string) => request<Workspace>('/api/v1/settings', {
    method: 'PATCH', body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
  }),
}
