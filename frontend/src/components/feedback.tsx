import { AlertCircle, Inbox, LoaderCircle } from 'lucide-react'
import { ApiError } from '@/api/client'

export function Loading({ label = 'Connecting to SkuPulse…' }: { label?: string }) {
  return <p className="feedback" role="status"><LoaderCircle className="animate-spin" />{label}</p>
}

export function ErrorNotice({ error }: { error: unknown }) {
  const message = error instanceof ApiError ? error.message : 'An unexpected error occurred.'
  return (
    <div className="feedback feedback-error" role="alert">
      <AlertCircle aria-hidden="true" />
      <div>
        <p>{message}</p>
        {error instanceof ApiError && error.requestId && (
          <p className="request-id">Request ID: {error.requestId}</p>
        )}
      </div>
    </div>
  )
}

export function EmptyNotice({ message }: { message: string }) {
  return <p className="feedback"><Inbox aria-hidden="true" />{message}</p>
}
