import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { App } from '@/pages/app'

const workspace = { timezone: 'UTC', base_currency: 'USD', as_of: '2026-12-06T08:00:00Z' }
const health = (mode: 'local' | 'demo') => Response.json({ status: 'ok', mode })

test('demo creates a local session and shows API data', async () => {
  const fetch = vi.fn()
    .mockImplementationOnce(() => health('demo'))
    .mockImplementationOnce(() => new Response(null, { status: 401 }))
    .mockImplementationOnce(() => Response.json({ mode: 'demo', csrf_token: 'csrf' }))
    .mockImplementationOnce(() => Response.json(workspace))
  vi.stubGlobal('fetch', fetch)
  render(<App />)

  expect(screen.getByRole('status')).toHaveTextContent('Connecting')
  expect(await screen.findByText('Connected')).toBeVisible()
  expect(screen.getByText('DEMO')).toBeVisible()
  expect(screen.getByText('USD')).toBeVisible()
  expect(fetch).toHaveBeenNthCalledWith(3, '/api/v1/auth/login',
    expect.objectContaining({ method: 'POST', body: '{}' }))
  expect(screen.getAllByRole('navigation')).toHaveLength(1)
  expect(screen.queryByRole('link', { name: 'Inventory' })).not.toBeInTheDocument()
})

test('local sign-in and sign-out use the API and CSRF token', async () => {
  let signedIn = false
  const session = { mode: 'local', csrf_token: 'csrf' }
  const fetch = vi.fn(async (path: string, options: RequestInit) => {
    if (path.endsWith('ready')) return health('local')
    if (path.endsWith('login')) {
      signedIn = true
      return Response.json(session)
    }
    if (path.endsWith('logout')) {
      expect(options.headers).toEqual({ 'X-CSRF-Token': 'csrf' })
      return new Response(null, { status: 204 })
    }
    if (path.endsWith('settings')) return Response.json(workspace)
    return signedIn ? Response.json(session) : new Response(null, { status: 401 })
  })
  vi.stubGlobal('fetch', fetch)
  render(<App />)
  const user = userEvent.setup()

  await user.type(await screen.findByLabelText('Password'), 'example-test-password')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('Connected')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
})

test('server errors surface the request ID and offer retry', async () => {
  const fetch = vi.fn().mockImplementationOnce(() => Response.json(
    { error: { message: 'The database is not ready.' } },
    { status: 503, headers: { 'X-Request-ID': 'example-request' } },
  )).mockImplementationOnce(() => health('local'))
    .mockImplementationOnce(() => new Response(null, { status: 401 }))
  vi.stubGlobal('fetch', fetch)
  render(<App />)
  expect(await screen.findByRole('alert')).toHaveTextContent('example-request')
  await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
})
