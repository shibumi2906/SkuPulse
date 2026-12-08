import { expect, test } from '@playwright/test'

test('demo loads at 360px from the running stack', { tag: '@demo' }, async ({ page }) => {
  test.skip(process.env.SKU_E2E_MODE !== 'demo', 'This case requires demo mode.')
  await page.setViewportSize({ width: 360, height: 800 })
  const response = await page.goto('/')
  expect(response?.headers()['content-security-policy']).toContain("frame-ancestors 'none'")
  await expect(page.getByText('DEMO', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Workspace', exact: true })).toBeVisible()
  await expect(page.getByText('Connected', { exact: true })).toBeVisible()
  await expect(page.locator('time')).toHaveAttribute('datetime', /2026-12-06T08:00:00/)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360)
  await page.getByRole('button', { name: 'Refresh' }).click()
  await expect(page.getByText('Connected', { exact: true })).toBeVisible()
})

test('local login and logout work in the browser', { tag: '@local' }, async ({ page }) => {
  test.skip(process.env.SKU_E2E_MODE !== 'local', 'This case requires local mode.')
  await page.goto('/')
  await expect(page.getByText('LOCAL', { exact: true })).toBeVisible()
  const password = process.env.SKU_E2E_PASSWORD
  const sessionSecret = process.env.SKU_E2E_SESSION_SECRET
  if (!password) throw new Error('SKU_E2E_PASSWORD is required')
  const scripts = await page.locator('script[src]').evaluateAll(
    (elements) => elements.map((element) => (element as HTMLScriptElement).src),
  )
  expect(scripts.length).toBeGreaterThan(0)
  for (const source of scripts) {
    const bundle = await page.request.get(source)
    expect(bundle.ok()).toBe(true)
    const text = await bundle.text()
    expect(text.includes(password)).toBe(false)
    if (sessionSecret) expect(text.includes(sessionSecret)).toBe(false)
  }
  await page.getByLabel('Password').fill('incorrect')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('Incorrect password.')
  await page.getByLabel('Password').fill(password)
  await page.getByLabel('Password').press('Enter')
  await expect(page.getByText('Connected', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByText('Connected', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect((await page.request.get('/api/v1/settings')).status()).toBe(401)
})
