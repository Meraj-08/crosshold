import type { ReactNode } from 'react'

export function Notice({ placeholder, notice }: { placeholder?: boolean; notice?: string }) {
  if (!placeholder) return null
  const stripped = (notice ?? 'No engine is connected; this is not a result.').replace(/^Placeholder data[.:]\s*/i, '')
  const text = stripped.charAt(0).toUpperCase() + stripped.slice(1)
  return (
    <div className="notice" role="status">
      <strong>Placeholder data.</strong> {text}
    </div>
  )
}

export function ErrorBox({ error }: { error: string | null | undefined }) {
  if (!error) return null
  return (
    <div className="error" role="alert">
      {error}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function Spinner({ label = 'Loading' }: { label?: string }) {
  return (
    <span className="spinner" role="status">
      <span className="spinner-dot" />
      {label}…
    </span>
  )
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="stat" title={hint}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  )
}
