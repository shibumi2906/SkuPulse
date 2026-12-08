import { render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { Incidents } from '@/pages/incidents'

test('dry-run status mismatch remains visible without an external issue link', async () => {
  const row = {
    id: 'demo', account: { name: 'Marketplace' }, sku: 'FLASH-001', rule_type: 'INV_STOCKOUT',
    business_state: 'ACTIVE', workflow_state: 'DONE', severity: 'CRITICAL', version: 3,
    episode_no: 1, first_seen_at: '2026-12-06T08:00:00Z', evidence: {},
    jira: {
      mode: 'dry_run', state: 'SYNCED', issue_key: 'DEMO-1', issue_url: null, status: 'Done',
      mismatch: true, can_retry: false, can_link: false,
    },
  }
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(
    path.includes('/events') ? { items: [], total: 0 } : row,
  )))
  render(<Incidents id="demo" csrf="test" revision={0} />)
  await screen.findByText('DEMO-1')
  expect(screen.getByTestId('business-state')).toHaveTextContent(/^active$/)
  expect(screen.getByText('Jira status differs from the business incident status.')).toBeVisible()
  expect(screen.queryByRole('link', { name: 'DEMO-1' })).toBeNull()
})
