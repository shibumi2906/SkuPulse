import { act, renderHook, waitFor } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { useInventoryJobs } from '@/lib/inventory'

test('inventory operations use persisted job status and refresh after completion', async () => {
  const status = {
    status: 'SUCCEEDED', stage: 'COMPLETE', progress: 100, error: null,
    run_id: 'run-id', as_queued_at: '2026-12-06T08:00:00Z',
  }
  const fetch = vi.fn(async (path: string) => {
    if (path === '/api/v1/simulator/trigger') return Response.json({ job_id: 'job-id' }, { status: 202 })
    if (path === '/api/v1/jobs/job-id') return Response.json(status)
    return new Response(null, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  const { result } = renderHook(() => useInventoryJobs('csrf-test'))
  await act(() => result.current.start('FLASH_SALE'))
  await waitFor(() => expect(result.current.revision).toBe(1))
  expect(result.current.info).toEqual(status)
  expect(result.current.busy).toBe(false)
  expect(fetch).toHaveBeenNthCalledWith(1, '/api/v1/simulator/trigger', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ scenario: 'FLASH_SALE' }),
    headers: expect.objectContaining({ 'X-CSRF-Token': 'csrf-test', 'Idempotency-Key': expect.any(String) }),
  }))
  expect(fetch).toHaveBeenNthCalledWith(2, '/api/v1/jobs/job-id', expect.anything())
})

