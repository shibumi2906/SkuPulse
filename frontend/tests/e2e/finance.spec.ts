import { expect, test, type Page } from '@playwright/test'

async function completed(page: Page, label: string, endpoint: string) {
  const responsePromise = page.waitForResponse((response) =>
    response.url().endsWith(endpoint) && response.request().method() === 'POST')
  await page.getByRole('button', { name: label, exact: true }).click()
  const response = await responsePromise
  expect(response.status()).toBe(202)
  const { job_id } = await response.json()
  await expect.poll(async () => {
    const job = await page.request.get(`/api/v1/jobs/${job_id}`)
    return (await job.json()).status
  }, { timeout: 15_000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
  await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
}

test('finance chart switches currency and Ad burn creates one grounded incident and dry-run issue',
  { tag: '@stage7' }, async ({ page, baseURL }) => {
    test.setTimeout(70_000)
    page.setDefaultTimeout(12_000)
    const outbound: string[] = []
    page.on('request', (request) => {
      if (baseURL && new URL(request.url()).origin !== new URL(baseURL).origin) outbound.push(request.url())
    })
    await page.goto('/#overview')
    await page.getByRole('button', { name: 'Reset demo', exact: true }).click()
    await completed(page, 'Confirm reset', '/api/v1/simulator/reset')
    await page.getByRole('combobox', { name: 'Currency', exact: true }).selectOption('USD')
    const chart = page.getByRole('region', { name: 'Financial performance (USD)' })
    await expect(chart.getByRole('application')).toBeVisible()
    await expect(chart.locator('path[name="Net revenue"]')).toHaveAttribute('d', /^M.+L/)
    await chart.getByText('Daily financial data').click()
    const lastRow = chart.getByRole('row').last()
    const initial = await lastRow.getByRole('cell').first().innerText()
    await page.getByRole('combobox', { name: 'Currency', exact: true }).selectOption('EUR')
    const converted = page.getByRole('region', { name: 'Financial performance (EUR)' })
    await expect(converted.getByRole('application')).toBeVisible()
    await expect(converted.locator('path[name="Net revenue"]')).toHaveAttribute('d', /^M.+L/)
    await expect(converted.getByRole('row').last().getByRole('cell').first()).not.toHaveText(initial)
    await page.getByRole('combobox', { name: 'Date range', exact: true }).selectOption('30')
    await expect(converted.getByRole('row')).toHaveCount(31)
    await page.getByRole('combobox', { name: 'Account', exact: true }).selectOption({ label: 'Marketplace Demo' })
    await expect(page.getByText('Coverage: complete.', { exact: false })).toBeVisible()

    await completed(page, 'Ad burn', '/api/v1/simulator/trigger')
    const brief = page.getByRole('region', { name: 'Daily brief' })
    const alert = brief.getByRole('link', { name: 'Advertising cost ratio spike' })
    await expect(alert).toBeVisible()
    await completed(page, 'Refresh inventory', '/api/v1/sync/run')
    await expect(alert).toHaveCount(1)
    await alert.click()
    const jira = page.getByRole('region', { name: 'Jira delivery' })
    await expect(jira.getByText(/^DEMO-\d+$/)).toBeVisible({ timeout: 12_000 })
    const analysis = page.getByRole('region', { name: 'AI analysis' })
    await expect(analysis.getByText('Current finalized rate: 47.00%.')).toBeVisible({ timeout: 12_000 })
    await expect(analysis.getByText('Mean baseline daily rate: 18.00%.')).toBeVisible()
    const response = await page.request.get('/api/v1/incidents?rule_type=ADS_ACOS')
    const incidents = await response.json()
    expect(incidents.total).toBe(1)
    expect(incidents.items[0].severity).toBe('CRITICAL')
    expect(Number(incidents.items[0].impact_amount)).toBe(290)

    await page.getByRole('link', { name: 'Data & Settings', exact: true }).click()
    await page.getByLabel('Find a listing by SKU or title').fill('ADS-001')
    await page.getByRole('combobox', { name: 'Rule scope', exact: true }).selectOption(incidents.items[0].listing_id)
    const rules = page.locator('form').filter({ has: page.getByRole('heading', { name: 'ACoS spike' }) })
    await rules.getByLabel('Minimum spend (original currency)', { exact: true }).fill('75')
    await rules.getByRole('button', { name: 'Save rule' }).click()
    await expect(rules.getByText('Rule saved.', { exact: false })).toBeVisible()
    const listingRules = await page.request.get(`/api/v1/rules?listing_id=${incidents.items[0].listing_id}`)
    const config = (await listingRules.json()).find((rule: { rule_type: string }) => rule.rule_type === 'ADS_ACOS')
    expect(config.version).toBe(1)
    expect(Number(config.params.min_spend)).toBe(75)
    expect(outbound).toEqual([])
  })
