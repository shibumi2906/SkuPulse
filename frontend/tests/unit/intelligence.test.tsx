import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { IncidentAnalysis } from '@/pages/intelligence'

test('fallback analysis labels the source and copies the grounded draft as text', async () => {
  const writeText = vi.fn(async () => {})
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  render(<IncidentAnalysis analysis={{
    status: 'FALLBACK', provider: 'mock', requested_provider: 'gemini', model: 'deterministic-v1',
    prompt_version: 'inventory-v1', evidence_hash: 'snapshot', current_evidence: true, completed_at: null,
    error: 'AI_QUOTA', output: {
      facts: [{ evidence_id: 'stock', explanation: 'Available stock: 130 units.' }],
      hypotheses: [], recommended_actions: [{ action_type: 'REORDER', explanation: 'Review next order.', evidence_ids: ['reorder'] }],
      draft: { kind: 'PO_REQUEST', subject: 'Request', body: 'Please confirm 10 units.', evidence_ids: ['reorder'] },
      limitations: [],
    },
  }} />)
  expect(screen.getByText(/Gemini unavailable/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Copy draft' }))
  await screen.findByText('Draft copied.')
  expect(writeText).toHaveBeenCalledWith('Request\n\nPlease confirm 10 units.')
})
