import { useCallback, useEffect, useState } from 'react'
import { api, DATASETS, type Dataset, type Health } from './api'
import { EvidenceDrawer } from './components/Evidence'
import { AskView } from './views/AskView'
import { BenchmarksView } from './views/BenchmarksView'
import { HistoryView } from './views/HistoryView'

type View = 'ask' | 'history' | 'benchmarks'
const VIEWS: { id: View; label: string; hint: string }[] = [
  { id: 'ask', label: 'Watchlist', hint: 'Ask across companies and see the path' },
  { id: 'history', label: 'History', hint: 'Compare disclosures across fiscal periods' },
  { id: 'benchmarks', label: 'Benchmarks', hint: 'Every system, every question' },
]

function viewFromHash(): View {
  const id = window.location.hash.replace('#/', '').split('?')[0]
  return (VIEWS.find((v) => v.id === id)?.id ?? 'ask') as View
}

export default function App() {
  const [view, setView] = useState<View>(viewFromHash)
  const [selection, setDataset] = useState<Dataset>(() => (localStorage.getItem('crosshold.dataset') as Dataset) || 'finmultihopqa')
  const [health, setHealth] = useState<Health | null>(null)
  const demo = health?.engine.name === 'demo'
  const dataset = demo && view !== 'benchmarks' ? 'finmultihopqa' : selection
  const [healthError, setHealthError] = useState(false)
  const [evidence, setEvidence] = useState<{ id: string; highlight?: string } | null>(null)

  useEffect(() => {
    const onHash = () => setView(viewFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    localStorage.setItem('crosshold.dataset', dataset)
  }, [dataset])

  useEffect(() => {
    api
      .health()
      .then((h) => {
        setHealth(h)
        setHealthError(false)
      })
      .catch(() => setHealthError(true))
  }, [])

  const openPassage = useCallback((id: string, highlight?: string) => setEvidence({ id, highlight }), [])
  const closePassage = useCallback(() => setEvidence(null), [])
  const engine = health?.engine
  const info = health?.datasets?.[dataset]

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
            <rect width="32" height="32" rx="7" fill="#123c36" />
            <circle cx="10" cy="11" r="3.2" fill="#e9c46a" />
            <circle cx="22" cy="11" r="3.2" fill="#f4f1ea" />
            <circle cx="16" cy="22" r="3.2" fill="#f4f1ea" />
            <path d="M10 11 16 22 22 11" stroke="#f4f1ea" strokeWidth="1.6" fill="none" />
          </svg>
          <div>
            <div className="wordmark">Crosshold</div>
            <div className="tagline">What connects the companies on your watchlist, traced through their SEC filings</div>
          </div>
        </div>
        <nav className="views" aria-label="Views">
          {VIEWS.map((v) => (
            <a key={v.id} href={`#/${v.id}`} className={v.id === view ? 'active' : ''} title={v.hint}>
              {v.label}
            </a>
          ))}
        </nav>
        <div className="topbar-right">
          <select disabled={demo && view !== 'benchmarks'} value={dataset} onChange={(e) => setDataset(e.target.value as Dataset)} aria-label="Dataset">
            {DATASETS.map((d) => (
              <option key={d.id} value={d.id}>
                {d.label}
              </option>
            ))}
          </select>
          <span
            className={'engine ' + (healthError ? 'down' : engine?.placeholder ? 'placeholder' : engine ? 'live' : '')}
            title={
              healthError
                ? 'API unreachable: run `make serve`'
                : engine
                  ? `engine ${engine.name}${engine.model ? `, model ${engine.model}` : ''}${engine.retrieve ? `, retrieve ${engine.retrieve}` : ''}`
                  : 'checking'
            }
          >
            <span className="engine-dot" />
            {healthError
              ? 'API offline'
              : engine
                ? engine.placeholder
                  ? 'placeholder engine'
                  : engine.name === 'demo' ? 'Saved demo' : `Live · ${(engine.model ?? engine.name).replace(/^claude-/, '')}`
                : '…'}
          </span>
        </div>
      </header>

      {info && info.corpus_passages === null && (
        <div className="banner">
          The {dataset} corpus is not on disk. Rebuild it with <code>make freeze DATASET={dataset}</code>.
        </div>
      )}

      {(health || healthError) && <main className="content">
        {view === 'ask' && <AskView dataset={dataset} health={health} openPassage={openPassage} />}
        {view === 'history' && <HistoryView demo={engine?.name === 'demo'} dataset={dataset} openPassage={openPassage} />}
        {view === 'benchmarks' && <BenchmarksView key={dataset} demo={demo} dataset={dataset} openPassage={openPassage} />}
      </main>}

      <EvidenceDrawer dataset={dataset} passageId={evidence?.id ?? null} highlight={evidence?.highlight} onClose={closePassage} />
    </div>
  )
}
