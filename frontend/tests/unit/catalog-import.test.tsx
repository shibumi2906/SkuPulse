import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Catalog } from '@/pages/catalog'
import { DataSettings } from '@/pages/data-settings'

const account = { id: 'account-id', name: 'CSV Shop', channel: 'CSV', enabled: true,
  currency: 'USD', capabilities: { SALES: true }, coverage: {}, timezone: 'UTC', marketplace_code: 'US' }
const workspace = { timezone: 'UTC', base_currency: 'USD', as_of: '2026-12-06T08:00:00Z', jira_auto_close: true }

test('catalog search passes the selected account and query to the API', async () => {
  const queries: URL[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const url = new URL(path, 'http://localhost')
    if (url.pathname.endsWith('/accounts')) return Response.json({ items: [account], total: 1 })
    queries.push(url)
    return Response.json({ items: [], total: 0, offset: 0, limit: 20 })
  }))
  render(<Catalog />)
  const user = userEvent.setup()
  await screen.findByText('No listings match these filters.')
  await screen.findByRole('option', { name: 'CSV Shop' })
  await user.selectOptions(screen.getByLabelText('Account'), 'account-id')
  await user.type(screen.getByLabelText('Search SKU or title'), 'SKU-001')
  await user.click(screen.getByRole('button', { name: /^Search$/ }))
  expect(queries.at(-1)?.searchParams.get('q')).toBe('SKU-001')
  expect(queries.at(-1)?.searchParams.get('account_id')).toBe('account-id')
})

test('import posts the session CSRF value and blocks commit on row errors', async () => {
  const calls: RequestInit[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    if (path.includes('/accounts')) return Response.json({ items: [account], total: 1 })
    if (path.endsWith('/preview')) {
      calls.push(options)
      return Response.json({ content_sha256: 'test', counts: { products: 1 }, row_count: 1,
        error_count: 1, warnings: [], coverage: {},
        errors: [{ file: 'products.csv', row: 2, column: 'priority', code: 'INVALID_VALUE', message: 'Use true or false.' }],
      })
    }
    return Response.json({ items: [], total: 0 })
  }))
  render(<DataSettings workspace={workspace} csrf="csrf-test" />)
  const user = userEvent.setup()
  await screen.findByRole('option', { name: 'CSV Shop' })
  await user.selectOptions(screen.getByLabelText('Import account'), 'account-id')
  await user.selectOptions(screen.getByLabelText('Dataset'), 'products')
  await user.upload(screen.getByLabelText('Import file'), new File(['test'], 'products.csv', { type: 'text/csv' }))
  const preview = screen.getByRole('button', { name: 'Preview import' })
  expect(preview).toBeEnabled()
  fireEvent.submit(preview.closest('form')!)
  expect(await screen.findByText('Use true or false.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Commit import' })).toBeDisabled()
  expect(calls[0].headers).toEqual({ 'X-CSRF-Token': 'csrf-test' })
  expect((calls[0].body as FormData).get('dataset')).toBe('products')
})

