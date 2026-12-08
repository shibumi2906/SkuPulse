import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, type JobAction, type JobView, type Quality, type Risk } from '@/api/client'

export const riskLabels: Record<Risk, string> = {
  CRITICAL: 'Critical', WARNING: 'Warning', HEALTHY: 'Healthy', UNKNOWN: 'Unknown',
}

const qualityLabels: Record<Quality['status'], string> = {
  COMPLETE: 'Complete', PARTIAL: 'Partial', STALE: 'Stale', UNKNOWN: 'Unknown',
}
const qty = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const timestamp = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' })

export function quantity(value: number | string | null) {
  return value === null ? 'N/A' : qty.format(Number(value))
}

export function utcTime(value: string | null) {
  return value === null ? 'N/A' : `${timestamp.format(new Date(value))} UTC`
}

export function qualityLabel(quality: Quality) {
  return qualityLabels[quality.status]
}

export function reasonLabel(reason: string) {
  return reason.toLowerCase().replaceAll('_', ' ')
}

export function useInventoryJobs(csrf: string | null) {
  const [active, setActive] = useState<string | null>(null)
  const [info, setInfo] = useState<JobView | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [submitting, setSubmitting] = useState(false)
  const [revision, setRevision] = useState(0)
  const settled = useRef<string | null>(null)
  const retry = useRef<{ action: JobAction; key: string } | null>(null)

  useEffect(() => {
    if (!csrf) {
      setActive(null)
      setInfo(null)
      setError(null)
      retry.current = null
      settled.current = null
    }
  }, [csrf])

  const adopt = useCallback((jobId: string | null) => {
    if (jobId && settled.current !== jobId) setActive((existing) => existing ?? jobId)
  }, [])

  useEffect(() => {
    if (!active || !csrf) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const job = await api.job(active, controller.signal)
        setInfo(job)
        setError(null)
        if (job.status !== 'RUNNING' && job.status !== 'PENDING') {
          settled.current = active
          setActive(null)
          setRevision((value) => value + 1)
          return
        }
      } catch (failure) {
        if (controller.signal.aborted) return
        setError(failure)
        if (failure instanceof ApiError && [401, 404].includes(failure.status)) {
          setActive(null)
          return
        }
      }
      timer = setTimeout(() => void poll(), 2000)
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [active, csrf])

  async function start(action: JobAction) {
    if (!csrf || active || submitting) return
    setError(null)
    setInfo(null)
    setSubmitting(true)
    const key = retry.current?.action === action ? retry.current.key : crypto.randomUUID()
    retry.current = { action, key }
    try {
      const result = await api.startJob(action, csrf, key)
      retry.current = null
      setActive(result.job_id)
    } catch (failure) {
      setError(failure)
      if (failure instanceof ApiError && failure.status !== 0) retry.current = null
      // An active job from another tab can be adopted through the overview.
      setRevision((value) => value + 1)
    } finally {
      setSubmitting(false)
    }
  }

  return { adopt, start, revision, info, error, busy: !!active || submitting }
}

export type InventoryJobs = ReturnType<typeof useInventoryJobs>

