import { useEffect, useRef, useState } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { api, COMPANY_NAMES, type Dataset, type FilingReference, type Passage } from '../api'
import { decodeEntities } from '../passages'

interface Props {
  dataset: Dataset
  passageId: string
  highlight?: string
  onClose: () => void
}

/** The original passage, unchanged, and where it sits in the filing. */
export function EvidenceDrawer({ dataset, passageId, highlight, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [state, setState] = useState<{ passage?: Passage; ref?: FilingReference; error?: string; loading: boolean }>({
    loading: true,
  })

  useEffect(() => {
    let live = true
    api
      .evidence(dataset, passageId)
      .then((body) => live && setState({ passage: body.passage, ref: body.filing_reference, loading: false }))
      .catch((err: Error) => live && setState({ error: err.message, loading: false }))
    return () => {
      live = false
    }
  }, [dataset, passageId])

  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])

  const { passage, ref } = state
  return (
    <dialog ref={dialog} className="drawer-backdrop" aria-label="Source passage" onCancel={onClose} onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()} aria-label="Source passage">
        <header className="drawer-head">
          <div>
            <div className="eyebrow">Source passage</div>
            <h2>
              {passage
                ? `${COMPANY_NAMES[passage.company] ?? passage.company} · ${passage.filing_type ?? ''} ${passage.fiscal_year ? 'FY' + passage.fiscal_year : (passage.filing_date ?? '')}`
                : state.loading
                  ? 'Loading…'
                  : 'Unavailable'}
            </h2>
            <code className="pid">{passageId}</code>
          </div>
          <button className="icon-btn round" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </header>
        {state.error && <p className="error">{state.error}</p>}
        {ref && (
          <dl className="ref-grid">
            {ref.source_file && (
              <>
                <dt>File</dt>
                <dd>{ref.source_file}</dd>
              </>
            )}
            {ref.page && (
              <>
                <dt>Page</dt>
                <dd>{ref.page.replace('page_', '')}</dd>
              </>
            )}
            {ref.chunk && (
              <>
                <dt>Chunk</dt>
                <dd>{ref.chunk.replace('chunk_', '')}</dd>
              </>
            )}
            {ref.filing_date && (
              <>
                <dt>Filed</dt>
                <dd>{ref.filing_date}</dd>
              </>
            )}
            {ref.section && (
              <>
                <dt>Section</dt>
                <dd>{ref.section}</dd>
              </>
            )}
            {ref.source_url && (
              <>
                <dt>Source</dt>
                <dd>
                  <a className="ext" href={ref.source_url} target="_blank" rel="noreferrer">
                    Open filing on SEC.gov <ExternalLink size={13} />
                  </a>
                </dd>
              </>
            )}
          </dl>
        )}
        {state.loading && (
          <div className="skeleton" aria-hidden>
            <span />
            <span />
            <span />
          </div>
        )}
        {passage && <PassageText text={passage.text} highlight={highlight} />}
      </aside>
    </dialog>
  )
}

const STOP = new Set(
  'the a an and or of in on for to by with what how which did does is are was were from that this its their as at'.split(' '),
)

/** Passage text with the question's content words marked. Tables keep their monospace layout. */
function PassageText({ text, highlight }: { text: string; highlight?: string }) {
  const words = (highlight ?? '')
    .toLowerCase()
    .match(/[a-z0-9][a-z0-9.%-]{2,}/g)
    ?.filter((w) => !STOP.has(w))
  const pattern = words?.length
    ? new RegExp(`\\b(${[...new Set(words)].map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\b`, 'gi')
    : null
  const blocks = decodeEntities(text)
    .trim()
    .split(/\n{2,}/)
  return (
    <div className="passage-text">
      {blocks.map((block, i) =>
        block.trimStart().startsWith('|') ? (
          <pre key={i} className="table-block">
            {block}
          </pre>
        ) : (
          <p key={i}>{pattern ? mark(block, pattern) : block}</p>
        ),
      )}
    </div>
  )
}

function mark(text: string, pattern: RegExp) {
  const parts = text.split(pattern)
  return parts.map((part, i) => (i % 2 === 1 ? <mark key={i}>{part}</mark> : part))
}
