import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'

async function done(page: Page, id: string) {
  await expect.poll(async () => (await (await page.request.get(`/api/v1/jobs/${id}`)).json()).status,
    { timeout: 15_000 }).toMatch(/^(SUCCEEDED|PARTIAL)$/)
}

async function runButton(page: Page, label: string, path: string) {
  const response = page.waitForResponse((reply) => reply.url().endsWith(path) && reply.request().method() === 'POST')
  await page.getByRole('button', { name: label, exact: true }).click()
  const queued = await response
  expect(queued.status()).toBe(202)
  await done(page, (await queued.json()).job_id)
  await expect(page.getByRole('button', { name: 'Refresh inventory' })).toBeEnabled()
}

async function reset(page: Page) {
  await page.getByRole('button', { name: 'Reset demo', exact: true }).click()
  await runButton(page, 'Confirm reset', '/api/v1/simulator/reset')
}

async function active(page: Page) {
  return (await (await page.request.get('/api/v1/incidents?business_state=ACTIVE')).json()).items
}

const screenshots = process.env.SKU_STAGE9_SCREENSHOT_DIR

test('the simulator replays all four scenarios from the same healthy baseline', { tag: '@stage9' }, async ({ page, baseURL }) => {
  test.setTimeout(95_000)
  const outbound: string[] = []
  page.on('request', (request) => {
    if (baseURL && new URL(request.url()).origin !== new URL(baseURL).origin) outbound.push(request.url())
  })
  await page.setViewportSize({ width: 1280, height: 860 })
  await page.goto('/#overview')
  await reset(page)
  expect(await active(page)).toEqual([])
  const baseline = (await (await page.request.get('/api/v1/settings')).json()).as_of
  if (screenshots) await page.screenshot({ path: join(screenshots, 'stage-9-overview.png'), animations: 'disabled' })
  await runButton(page, 'Flash sale', '/api/v1/simulator/trigger')
  const [flash] = await active(page)
  expect(await active(page)).toHaveLength(1)
  expect(flash.severity).toBe('CRITICAL')
  await runButton(page, 'Refresh inventory', '/api/v1/sync/run')
  expect((await active(page)).map((row: { id: string }) => row.id)).toEqual([flash.id])
  const getFlash = async () => (await (await page.request.get(`/api/v1/incidents/${flash.id}`)).json())
  await expect.poll(async () => (await getFlash()).jira.issue_key).toMatch(/^DEMO-\d+$/)
  const issue = (await getFlash()).jira.issue_key
  await runButton(page, 'Restock', '/api/v1/simulator/trigger')
  await expect.poll(async () => (await getFlash()).jira.status, { timeout: 12_000 }).toBe('Done')
  expect((await getFlash()).jira.issue_key).toBe(issue)
  expect(await active(page)).toEqual([])

  await reset(page)
  await runButton(page, 'Ad burn', '/api/v1/simulator/trigger')
  expect((await active(page)).map((row: { rule_type: string }) => row.rule_type)).toEqual(['ADS_ACOS'])
  await reset(page)
  expect(await active(page)).toEqual([])
  await runButton(page, 'Fee and offer', '/api/v1/simulator/trigger')
  expect((await active(page)).map((row: { rule_type: string }) => row.rule_type).sort()).toEqual(['FEE_VARIANCE', 'OFFER_LOST'])
  await reset(page)
  expect(await active(page)).toEqual([])
  await page.reload()
  expect((await (await page.request.get('/api/v1/settings')).json()).as_of).toBe(baseline)

  await page.setViewportSize({ width: 360, height: 800 })
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.locator('main')).toBeFocused()
  for (const [link, heading] of [
    ['Overview', 'Overview'], ['Inventory Runway', 'Inventory Runway'],
    ['Incidents', 'Incidents'], ['Data & Settings', 'Data & Settings'],
  ]) {
    await page.getByRole('link', { name: link, exact: true }).focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)
  }
  expect(outbound).toEqual([])
})

test('an authenticated CSV import feeds a forecast, acknowledgement and grounded draft', { tag: '@stage9' }, async ({ page, context, baseURL }) => {
  test.setTimeout(65_000)
  if (baseURL) await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: baseURL })
  await page.goto('/#overview')
  await expect(page.getByRole('heading', { name: 'Overview', exact: true })).toBeVisible()
  const session = await page.request.get('/api/v1/auth/session')
  const headers = { Origin: baseURL ?? '', 'X-CSRF-Token': (await session.json()).csrf_token }
  const created = await page.request.post('/api/v1/accounts', {
    headers, data: { name: 'Acceptance CSV', channel: 'CSV', external_account_id: 'stage9-demo',
      marketplace_code: 'US', timezone: 'America/Los_Angeles', currency: 'USD' },
  })
  expect(created.status()).toBe(201)
  const account = (await created.json()).id
  const csv = {
    products: 'sku,title,category,priority,active\nWALKTHROUGH-001,Acceptance supply kit,,true,true\n',
    listings: 'sku,external_listing_id,warehouse_code,lead_time_days,safety_buffer_days,target_cover_days,min_order_qty,pack_size,map_price,map_currency\nWALKTHROUGH-001,ACCEPTANCE,WH-DEMO,12,3,14,12,6,,\n',
    inventory: 'external_listing_id,warehouse_code,observed_at,available_qty,reserved_qty,inbound_qty_reported,own_price,currency,has_buy_box,comparable_offer_price\nACCEPTANCE,WH-DEMO,2026-12-06T07:45:00Z,20,0,0,100,USD,true,100\n',
    daily_metrics: 'external_listing_id,warehouse_code,business_date,currency,units_sold,orders,gross_revenue_ex_tax,discounts_ex_tax,refunds_ex_tax,cogs_net,marketplace_fees,fulfillment_cost,ad_spend,ad_revenue,returns_count,sessions,clicks,data_final,in_stock\n'
      + Array.from({ length: 30 }, (_, offset) => {
        const day = new Date(Date.UTC(2026, 11, 5 - offset)).toISOString().slice(0, 10)
        return `ACCEPTANCE,WH-DEMO,${day},USD,10,10,1000,0,0,300,100,50,180,1000,0,200,40,true,true\n`
      }).join(''),
  }
  for (const [dataset, content] of Object.entries(csv)) {
    const multipart = { account_id: account, dataset, file: {
      name: `${dataset}.csv`, mimeType: 'text/csv', buffer: Buffer.from(content),
    } }
    const preview = await page.request.post('/api/v1/imports/preview', { headers, multipart })
    expect(preview.status()).toBe(200)
    const report = await preview.json()
    const commit = await page.request.post('/api/v1/imports/commit', {
      headers, multipart: { ...multipart, expected_hash: report.content_sha256 },
    })
    expect(commit.status(), await commit.text()).toBe(201)
  }
  const sync = await page.request.post('/api/v1/sync/run', {
    headers: { ...headers, 'Idempotency-Key': 'stage9-import-forecast' }, data: { account_ids: [account] },
  })
  expect(sync.status()).toBe(202)
  await done(page, (await sync.json()).job_id)
  await page.goto('/#inventory')
  const listing = page.getByRole('button', { name: 'WALKTHROUGH-001', exact: true })
  await expect(listing).toBeVisible()
  await listing.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Forecast evidence' })).toBeVisible()
  if (screenshots) await page.screenshot({ path: join(screenshots, 'stage-9-forecast.png'), animations: 'disabled' })
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await listing.locator('xpath=ancestor::tr').getByRole('link', { name: 'View incident' }).click()
  await page.getByRole('combobox', { name: 'Action', exact: true }).selectOption('ACK')
  await page.getByRole('button', { name: 'Apply action' }).click()
  await expect(page.getByTestId('workflow-state')).toHaveText('acknowledged')
  await page.getByRole('button', { name: 'Copy draft' }).click()
  await expect(page.getByText('Draft copied.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('Please confirm availability')
})
