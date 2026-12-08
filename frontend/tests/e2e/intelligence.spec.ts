import { expect, test, type Page } from '@playwright/test'

async function complete(page: Page, label: string, endpoint: string) {
  const [response] = await Promise.all([
    page.waitForResponse((reply) => reply.url().endsWith(endpoint) && reply.request().method() === 'POST'),
    page.getByRole('button', { name: label, exact: true }).click(),
  ])
  expect(response.status()).toBe(202)
  const { job_id } = await response.json()
  await expect.poll(async () => {
    const reply = await page.request.get(`/api/v1/jobs/${job_id}`)
    return (await reply.json()).status
  }, { timeout: 15_000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
  await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
}

test('inventory incident gets grounded AI draft and recovers with the same Jira issue', { tag: '@stage6' }, async ({ page, context, baseURL }) => {
  test.setTimeout(80_000)
  if (baseURL) await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: baseURL })
  const outbound: string[] = []
  page.on('request', (request) => {
    if (baseURL && new URL(request.url()).origin !== new URL(baseURL).origin) outbound.push(request.url())
  })
  await page.goto('/#overview')
  const brief = page.getByRole('region', { name: 'Daily brief' })
  await expect(brief.getByText('No active incidents.')).toBeVisible({ timeout: 12_000 })
  await page.getByRole('button', { name: 'Reset demo', exact: true }).click()
  await complete(page, 'Confirm reset', '/api/v1/simulator/reset')
  await complete(page, 'Flash sale', '/api/v1/simulator/trigger')
  await expect(brief.getByText('Coverage 100%', { exact: false })).toBeVisible()
  if (process.env.SKU_STAGE6_SCREENSHOT) {
    await expect(brief.getByRole('link', { name: 'Inventory shortage risk' })).toBeVisible()
    await page.screenshot({ path: process.env.SKU_STAGE6_SCREENSHOT.replace(/\.png$/i, '-brief.png'), animations: 'disabled' })
  }
  await brief.getByRole('link', { name: 'Inventory shortage risk' }).click()
  const analysis = page.getByRole('region', { name: 'AI analysis' })
  await expect(analysis.getByText('First forecast shortage: day 9.')).toBeVisible({ timeout: 15_000 })
  await expect(analysis.getByRole('heading', { name: 'Replenishment draft' })).toBeVisible()
  const jira = page.getByRole('region', { name: 'Jira delivery' })
  const issue = jira.getByText(/^DEMO-\d+$/)
  await expect(issue).toBeVisible({ timeout: 10_000 })
  const key = await issue.innerText()
  const url = page.url()
  await analysis.getByRole('button', { name: 'Copy draft' }).click()
  await expect(analysis.getByText('Draft copied.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/Please confirm availability for \d+ units/)
  if (process.env.SKU_STAGE6_SCREENSHOT) {
    await analysis.screenshot({ path: process.env.SKU_STAGE6_SCREENSHOT, animations: 'disabled' })
  }
  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await complete(page, 'Restock', '/api/v1/simulator/trigger')
  await expect(brief.getByText('No active incidents.')).toBeVisible()
  await page.goto(url)
  await expect(page.getByTestId('business-state')).toHaveText('resolved')
  await expect(jira.getByTestId('jira-status')).toHaveText('Done', { timeout: 12_000 })
  await expect(jira.getByText(key, { exact: true })).toBeVisible()
  expect(outbound).toEqual([])
})
