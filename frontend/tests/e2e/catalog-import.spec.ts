import { expect, test } from '@playwright/test'

test('catalog filters and CSV preview, errors and commit use the running API', { tag: '@stage2' }, async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Catalog', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Catalog' })).toBeVisible()
  await expect(page.getByText('25 listings')).toBeVisible()
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page.getByText('SKU-025', { exact: true })).toBeVisible()
  await page.getByLabel('Search SKU or title').fill('FLASH-001')
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByText('1 listing', { exact: true })).toBeVisible()
  await expect(page.getByText('FLASH-001', { exact: true })).toBeVisible()

  await page.getByRole('link', { name: 'Data & Settings' }).click()
  await expect(page.getByRole('option', { name: 'Marketplace Demo' })).toBeAttached()
  await page.getByRole('button', { name: 'Add CSV account' }).click()
  await page.getByLabel('Account name').fill('Browser CSV')
  await page.getByLabel('External account ID').fill('browser-csv')
  await page.getByLabel('Marketplace code').fill('US')
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByText('Browser CSV', { exact: false }).first()).toBeAttached()
  await page.getByRole('combobox', { name: 'Import account', exact: true }).selectOption({ label: 'Browser CSV' })
  const dataset = page.getByRole('combobox', { name: 'Dataset', exact: true })
  await dataset.selectOption('products')

  async function chooseCsv(name: string, csv: string) {
    await page.getByLabel('Import file').setInputFiles({
      name, mimeType: 'text/csv', buffer: Buffer.from(csv),
    })
    await page.getByRole('button', { name: 'Preview import' }).click()
  }

  const productHeader = 'sku,title,category,priority,active\n'
  await chooseCsv('products.csv', productHeader + 'BROWSER-001,Browser Item,,1,true\n')
  const errors = page.getByRole('region', { name: 'Validation errors' })
  await expect(errors).toContainText('Use true or false.')
  await expect(errors.getByRole('cell', { name: '2', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Commit import' })).toBeDisabled()

  await chooseCsv('products.csv', productHeader + 'BROWSER-001,Browser Item,,true,true\n')
  await expect(page.getByText('1 row · 0 validation errors')).toBeVisible()
  await page.getByRole('button', { name: 'Commit import' }).click()
  await expect(page.getByText('Import completed.')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Import history' }).getByText('Browser CSV')).toBeVisible()

  await dataset.selectOption('listings')
  await chooseCsv('listings.csv', 'sku,external_listing_id,warehouse_code,lead_time_days,safety_buffer_days,'
    + 'target_cover_days,min_order_qty,pack_size,map_price,map_currency\nBROWSER-001,L-BROWSER,WH-BRW,10,2,14,1,1,,\n')
  await page.getByRole('button', { name: 'Commit import' }).click()
  await expect(page.getByText('Import completed.')).toBeVisible()
  await page.getByRole('link', { name: 'Catalog', exact: true }).click()
  await page.getByRole('combobox', { name: 'Account', exact: true }).selectOption({ label: 'Browser CSV' })
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByText('BROWSER-001', { exact: true })).toBeVisible()
  await expect(page.getByText('WH-BRW', { exact: true })).toBeVisible()
})

