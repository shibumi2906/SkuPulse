import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { Incidents } from '@/pages/incidents'

test('manual workflow close sends the current version and retains active business status', async () => {
  const url = '/api/v1/incidents/test-id'
  const detail = {
    id: 'test-id', account: { name: 'US' }, sku: 'FLASH-001', rule_type: 'INV_STOCKOUT',
    business_state: 'ACTIVE', workflow_state: 'OPEN', severity: 'CRITICAL', version: 3,
    episode_no: 1, first_seen_at: '2026-12-06T08:00:00Z', evidence: {},
  }
  const fetch = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === url + '/actions') {
      expect(JSON.parse(String(options?.body))).toEqual({
        expected_version: 3, action: 'CLOSE_WORKFLOW', reason: 'Warehouse following up',
      })
      expect(options?.headers).toMatchObject({ 'X-CSRF-Token': 'token' })
      detail.workflow_state = 'DONE'
      detail.version += 1
    } else if (path.startsWith(url + '/events?')) {
      return Response.json({ items: [], total: 0 })
    }
    return Response.json(detail)
  })
  vi.stubGlobal('fetch', fetch)
  render(<Incidents id="test-id" csrf="token" revision={0} />)
  await screen.findByRole('heading', { name: 'FLASH-001 · Stockout risk' })
  fireEvent.change(screen.getByLabelText('Action'), { target: { value: 'CLOSE_WORKFLOW' } })
  fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Warehouse following up' } })
  fireEvent.click(screen.getByRole('button', { name: 'Apply action' }))
  await screen.findByText('done')
  expect(screen.getByTestId('business-state')).toHaveTextContent(/^active$/)
})
