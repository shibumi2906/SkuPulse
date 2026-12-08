import { expect, test, type Page } from '@playwright/test'

async function complete(page: Page, name: string, endpoint: string) {
  const [response] = await Promise.all([
    page.waitForResponse((reply) => reply.url().endsWith(endpoint) && reply.request().method() === 'POST'),
    page.getByRole('button', { name, exact: true }).click(),
  ])
  expect(response.status()).toBe(202)
  const { job_id } = await response.json()
  await expect.poll(async () => {
    const reply = await page.request.get(`/api/v1/jobs/${job_id}`)
    return (await reply.json()).status
  }, { timeout: 15000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
  await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
}

test('incident actions and confirmed recovery appear on the same episode', { tag: '@stage4' }, async ({ page, baseURL }) => {
  test.setTimeout(70_000)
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
  }).toBe(true)
  await page.getByRole('button', { name: 'Reset demo' }).click()
  await complete(page, 'Confirm reset', '/api/v1/simulator/reset')
  await complete(page, 'Flash sale', '/api/v1/simulator/trigger')
  await expect(page.getByRole('heading', { name: 'Active incidents' }).locator('..')).toContainText('1')
  await page.getByRole('link', { name: 'Inventory Runway', exact: true }).click()
  await page.getByRole('link', { name: 'View incident' }).click()
  await expect(page.getByRole('heading', { name: 'FLASH-001 · Stockout risk' })).toBeVisible()
  const detail = page.url()
  const timeline = page.getByRole('region', { name: 'Incident timeline' })
  const action = page.getByRole('combobox', { name: 'Action', exact: true })

  await expect(action).toBeVisible()
  await action.selectOption('ACK')
  await page.getByRole('button', { name: 'Apply action' }).click()
  await expect(page.getByTestId('workflow-state')).toHaveText(/acknowledged/i)
  await expect(timeline).toContainText(/acknowledged/i)

  await action.selectOption('SNOOZE')
  const settings = await page.request.get('/api/v1/settings')
  const { as_of } = await settings.json()
  const future = new Date(new Date(as_of).getTime() + 3_600_000)
  const local = new Date(future.getTime() - future.getTimezoneOffset() * 60_000)
  await page.getByLabel('Until (local time)').fill(local.toISOString().slice(0, 16))
  await page.getByRole('button', { name: 'Apply action' }).click()
  await expect(page.getByTestId('workflow-state')).toHaveText(/snoozed/i)
  await expect(timeline).toContainText(/snoozed/i)

  await action.selectOption('CLOSE_WORKFLOW')
  await page.getByLabel('Reason').fill('Warehouse team is tracking the replenishment.')
  await page.getByRole('button', { name: 'Apply action' }).click()
  await expect(page.getByTestId('workflow-state')).toHaveText(/done/i)
  await expect(page.getByTestId('business-state')).toHaveText(/active/i)
  await expect(timeline).toContainText(/workflow closed/i)
  await expect(timeline).toContainText('Warehouse team is tracking the replenishment.')

  await page.getByRole('link', { name: 'Overview', exact: true }).click()
  await complete(page, 'Restock', '/api/v1/simulator/trigger')
  await page.goto(detail)
  await expect(page.getByTestId('business-state')).toHaveText(/resolved/i)
  await expect(timeline).toContainText(/resolved/i)
  await page.setViewportSize({ width: 360, height: 800 })
  await page.getByRole('link', { name: 'Back to incidents' }).click()
  await page.getByRole('combobox', { name: 'Business status' }).selectOption('RESOLVED')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByRole('link', { name: 'FLASH-001 · Stockout risk' }).first()).toBeVisible()
  expect(outbound).toEqual([])
})
