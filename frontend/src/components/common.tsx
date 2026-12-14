import type { ReactNode } from 'react'
import { decodeEntities } from '../passages'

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

/** Text with the words of `terms` marked, matching any ending (segment, segments, segmental). */
export function Highlight({ text: raw, terms }: { text: string; terms: string }) {
  const text = decodeEntities(raw)
  const stems = [...new Set(terms.toLowerCase().match(/[a-z0-9]{3,}/g) ?? [])]
    .filter((w) => !['and', 'the', 'for', 'with', 'from', 'that'].includes(w))
    .map((w) => w.replace(/(ies|es|s)$/, '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (!stems.length) return <>{text}</>
  const parts = text.split(new RegExp(`\\b(${stems.join('|')}\\w*)`, 'gi'))
  return <>{parts.map((part, i) => (i % 2 === 1 ? <mark key={i}>{part}</mark> : part))}</>
}

/** The serif page title used across the workspace, matching the landing page. */
export function PageHead({
  eyebrow,
  title,
  lede,
  aside,
}: {
  eyebrow: string
  title: ReactNode
  lede?: ReactNode
  aside?: ReactNode
}) {
  return (
    <header className="page-head">
      <div className="page-head-text">
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        {lede && <p className="lede">{lede}</p>}
      </div>
      {aside && <div className="page-head-aside">{aside}</div>}
    </header>
  )
}

/** A marker highlight, as on the landing page. */
export function Mark({ children }: { children: ReactNode }) {
  return <mark className="hl">{children}</mark>
}
