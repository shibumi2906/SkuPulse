import { expect, test } from '@playwright/test'

test('Fee and offer creates separate incidents and a grounded draft', { tag: '@stage8' }, async ({ page }) => {
  test.setTimeout(45_000)
  await page.goto('/#overview')
  async function run(label: string, path: string) {
    const response = page.waitForResponse((reply) => reply.url().endsWith(path) && reply.request().method() === 'POST')
    await page.getByRole('button', { name: label, exact: true }).click()
    const queued = await response
    expect(queued.status()).toBe(202)
    const { job_id } = await queued.json()
    await expect.poll(async () => (await (await page.request.get(`/api/v1/jobs/${job_id}`)).json()).status,
      { timeout: 12_000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
    await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
  }
  await page.getByRole('button', { name: 'Reset demo', exact: true }).click()
  await run('Confirm reset', '/api/v1/simulator/reset')
  await run('Fee and offer', '/api/v1/simulator/trigger')
  await expect(page.getByText('Actual charge variance (one-time)', { exact: true })).toBeVisible()
  const brief = page.getByRole('region', { name: 'Daily brief' })
  await expect(brief.getByRole('link', { name: 'Featured offer lost' })).toBeVisible()
  await brief.getByRole('link', { name: 'Marketplace fee variance' }).click()
  await expect(page.getByRole('heading', { name: 'Fee dispute draft' })).toBeVisible({ timeout: 12_000 })
  await expect(page.getByRole('region', { name: 'Jira delivery' }).getByText(/^DEMO-\d+$/)).toBeVisible()
})
