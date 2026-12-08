import { expect, test, type Page } from '@playwright/test'

async function job(page: Page, name: string, endpoint: string) {
  const [response] = await Promise.all([
    page.waitForResponse((reply) => reply.url().endsWith(endpoint) && reply.request().method() === 'POST'),
    page.getByRole('button', { name, exact: true }).click(),
  ])
  expect(response.status()).toBe(202)
  const { job_id } = await response.json()
  await expect.poll(async () => {
    const result = await page.request.get(`/api/v1/jobs/${job_id}`)
    return (await result.json()).status
  }, { timeout: 15_000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
  await expect(page.getByRole('button', { name: 'Refresh inventory', exact: true })).toBeEnabled()
}

test('dry-run Jira links one issue and closes the same issue after recovery', { tag: '@stage5' }, async ({ page, baseURL }) => {
  test.setTimeout(75_000)
  const outbound: string[] = []
  page.on('request', (request) => {
    if (baseURL && new URL(request.url()).origin !== new URL(baseURL).origin) outbound.push(request.url())
  })
  await page.goto('/#overview')
  await expect(page.getByRole('heading', { name: 'Active incidents' })).toBeVisible()
  await expect.poll(async () => {
    const response = await page.request.get('/api/v1/dashboard/overview')
    const summary = await response.json()
    return summary.listings === 25 && summary.active_job_id === null
  }, { timeout: 15_000 }).toBe(true)
  await page.getByRole('button', { name: 'Reset demo' }).click()
  await job(page, 'Confirm reset', '/api/v1/simulator/reset')
  await job(page, 'Flash sale', '/api/v1/simulator/trigger')
  await page.getByRole('link', { name: 'Incidents', exact: true }).click()
  await page.getByRole('link', { name: 'FLASH-001 · Stockout risk' }).click()
  const detailUrl = page.url()
  const jira = page.getByRole('region', { name: 'Jira delivery' })
  const issue = jira.getByText(/^DEMO-\d+$/)
  await expect(issue).toBeVisible({ timeout: 12_000 })
  const key = await issue.innerText()
  await expect(jira.getByTestId('jira-status')).toHaveText('Open')
  await expect(jira.getByRole('link', { name: key })).toHaveCount(0)
  await expect(jira.getByText('dry run')).toBeVisible()

  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await job(page, 'Refresh inventory', '/api/v1/sync/run')
  await page.goto(detailUrl)
  await expect(jira.getByText(key, { exact: true })).toBeVisible()
  const timeline = page.getByRole('region', { name: 'Incident timeline' })
  await expect(timeline.getByText('jira linked', { exact: true })).toHaveCount(1)

  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await job(page, 'Restock', '/api/v1/simulator/trigger')
  await page.goto(detailUrl)
  await expect(jira.getByTestId('jira-status')).toHaveText('Done', { timeout: 12_000 })
  await expect(jira.getByText(key, { exact: true })).toBeVisible()
  await expect(page.getByTestId('business-state')).toHaveText('resolved')
  await expect(timeline.getByText('jira status changed', { exact: true })).toBeVisible()

  await page.getByRole('link', { name: 'Data & Settings' }).click()
  await expect(page.getByRole('heading', { name: 'Jira integration' })).toBeVisible()
  await expect(page.getByText('dry run')).toBeVisible()
  expect(outbound).toEqual([])
})
