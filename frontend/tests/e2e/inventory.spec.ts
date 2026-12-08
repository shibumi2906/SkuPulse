import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

async function finishJob(page: Page, button: string, path: string) {
  const start = performance.now()
  const [response] = await Promise.all([
    page.waitForResponse((result) => result.url().endsWith(path) && result.request().method() === 'POST'),
    page.getByRole('button', { name: button, exact: true }).click(),
  ])
  expect(response.status()).toBe(202)
  const { job_id } = await response.json()
  await expect.poll(async () => {
    const state = await page.request.get(`/api/v1/jobs/${job_id}`)
    return (await state.json()).status
  }, { timeout: 15000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
  console.log(`${button} · request to terminal job state ${((performance.now() - start) / 1000).toFixed(2)}s`)
  await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
}

test('demo reset, flash sale and restock recalculate the persisted inventory forecast', { tag: '@stage3' },
  async ({ page, baseURL }) => {
    test.setTimeout(65_000)
    const outbound = new Set<string>()
    page.on('request', (request) => {
      const destination = new URL(request.url())
      if (baseURL && destination.origin !== new URL(baseURL).origin) outbound.add(destination.origin)
    })
    await page.setViewportSize({ width: 1280, height: 900 })
    await page.goto('/#overview')
    const overview = page.getByRole('link', { name: 'Overview', exact: true })
    const inventory = page.getByRole('link', { name: 'Inventory Runway', exact: true })
    await expect(page.getByRole('heading', { name: 'At-risk SKUs' })).toBeVisible()
    await expect.poll(async () => {
      const state = await page.request.get('/api/v1/dashboard/overview')
      const summary = await state.json()
      return summary.listings === 25 && summary.active_job_id === null
    }).toBe(true)
    await page.getByRole('button', { name: 'Reset demo', exact: true }).click()
    await finishJob(page, 'Confirm reset', '/api/v1/simulator/reset')

    await inventory.click()
    const row = page.getByRole('row').filter({ has: page.getByRole('button', { name: 'FLASH-001', exact: true }) })
    await expect(row.getByRole('cell', { name: 'Healthy', exact: true })).toBeVisible()
    await expect(row.getByRole('cell', { name: '24', exact: true })).toBeVisible()
    await expect(row.getByRole('cell', { name: 'Day 25', exact: true })).toBeVisible()

    await overview.click()
    await finishJob(page, 'Flash sale', '/api/v1/simulator/trigger')
    await expect(page.getByText('1 critical · 0 warning', { exact: true })).toBeVisible()
    await inventory.click()
    await expect(row.getByRole('cell', { name: 'Critical', exact: true })).toBeVisible()
    await expect(row.getByRole('cell', { name: '130', exact: true })).toBeVisible()
    await row.getByRole('button', { name: 'FLASH-001', exact: true }).click()
    const drawer = page.getByRole('dialog', { name: 'FLASH-001 forecast' })
    await expect(drawer.getByText('Day 9', { exact: true })).toBeVisible()
    await expect(drawer.getByText('Required', { exact: true })).toBeVisible()
    await expect(drawer.locator('.recharts-surface')).toBeVisible()
    if (process.env.SKU_STAGE3_SCREENSHOT) {
      await page.screenshot({ path: process.env.SKU_STAGE3_SCREENSHOT, animations: 'disabled' })
    }
    await page.keyboard.press('Escape')
    await expect(drawer).toHaveCount(0)

    await overview.click()
    await finishJob(page, 'Refresh inventory', '/api/v1/sync/run')
    await expect(page.getByText('1 critical · 0 warning', { exact: true })).toBeVisible()
    await finishJob(page, 'Restock', '/api/v1/simulator/trigger')
    await expect(page.getByText('0 critical · 0 warning', { exact: true })).toBeVisible()
    await inventory.click()
    await page.getByLabel('Search SKU or title').fill('FLASH-001')
    await page.getByRole('button', { name: 'Search', exact: true }).click()
    await expect(row.getByRole('cell', { name: 'Healthy', exact: true })).toBeVisible()
    await expect(row.getByRole('cell', { name: '1,030', exact: true })).toBeVisible()
    await expect(page.getByText('DEMO-1', { exact: true })).toHaveCount(0)
    expect([...outbound]).toEqual([])
  })

