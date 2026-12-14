import { useCallback, useEffect, useState } from 'react'
import { ChartColumn, Database, History, MessagesSquare, RefreshCw } from 'lucide-react'
import { api, DATASETS, type Dataset, type Health } from './api'
import { EvidenceDrawer } from './components/Evidence'
import { AskView } from './views/AskView'
import { BenchmarksView } from './views/BenchmarksView'
import { HistoryView } from './views/HistoryView'
import { Landing } from './views/Landing'

const VIEWS = [
  { id: 'ask', label: 'Research', icon: MessagesSquare },
  { id: 'history', label: 'Filing history', icon: History },
  { id: 'benchmarks', label: 'Benchmarks', icon: ChartColumn },
]

const HOME = { id: 'home', label: 'Graph RAG for SEC filings', icon: MessagesSquare }

function currentView() {
  const route = location.hash.split('?')[0]
  if (route === '' || route === '#' || route === '#/') return HOME
  return VIEWS.find((v) => '#/' + v.id === route) ?? VIEWS[0]
}

function initialDataset() {
  const selected = new URLSearchParams(location.hash.split('?')[1]).get('dataset') || localStorage.getItem('crosshold.dataset')
  return DATASETS.find((d) => d.id === selected)?.id ?? 'finmultihopqa'
}

export default function App() {
  const [view, setView] = useState(currentView)
  const [selection, setDataset] = useState<Dataset>(initialDataset)
  const [health, setHealth] = useState<Health | null>(null)
  const demo = health?.engine.name === 'demo'
  const locked = demo && view.id !== 'benchmarks'
  const dataset = locked ? 'finmultihopqa' : selection
  const [healthError, setHealthError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [evidence, setEvidence] = useState<{ id: string; highlight?: string } | null>(null)

  useEffect(() => {
    const onHash = () => {
      setView(currentView())
      setEvidence(null)
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    document.title = view.label + ' · Crosshold'
    localStorage.setItem('crosshold.dataset', selection)
  }, [selection, view])

  useEffect(() => {
    let active = true
    api
      .health()
      .then((h) => active && setHealth(h))
      .catch(() => active && setHealthError(true))
    return () => {
      active = false
    }
  }, [attempt])

  const openPassage = useCallback((id: string, highlight?: string) => setEvidence({ id, highlight }), [])
  const closePassage = useCallback(() => setEvidence(null), [])
  const engine = health?.engine
  const info = health?.datasets?.[dataset]

  if (view.id === 'home') return <Landing />

  return (
    <div className="app">
      <header className="topbar">
        <div className="bar-inner">
          <a className="brand" href="#/">
            <img src="/favicon.svg" alt="" width="35" height="35" />
            Crosshold
          </a>
          <nav className="views" aria-label="Workspace">
            {VIEWS.map(({ id, label, icon: Icon }) => (
              <a key={id} href={'#/' + id} aria-current={id === view.id ? 'page' : undefined}>
                <Icon size={17} />
                {label}
              </a>
            ))}
          </nav>
          <div className="topbar-right">
            <label className="dataset">
              <Database size={15} />
              <select
                disabled={locked}
                value={dataset}
                onChange={(e) => {
                  window.history.replaceState(null, '', '#/' + view.id)
                  setDataset(e.target.value as Dataset)
                }}
                aria-label="Dataset"
              >
                {DATASETS.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.label}
                  </option>
                ))}
              </select>
            </label>
            {healthError ? (
              <button
                className="engine down"
                onClick={() => {
                  setHealthError(false)
                  setAttempt((n) => n + 1)
                }}
              >
                <RefreshCw size={14} />
                Retry API
              </button>
            ) : (
              <span
                className={'engine ' + (engine?.placeholder ? 'placeholder' : engine ? 'live' : '')}
                title={[engine?.name, engine?.model, engine?.retrieve].filter(Boolean).join(' · ')}
              >
                <span className="engine-dot" />
                {!engine
                  ? 'Connecting'
                  : demo
                    ? 'Saved demo'
                    : engine.placeholder
                      ? 'Demo mode'
                      : engine.mode === 'replay'
                        ? 'Replay'
                        : 'Live'}
              </span>
            )}
          </div>
        </div>
      </header>
      {info?.corpus_passages === null && (
        <div className="banner">
          Filing data unavailable. Rebuild with <code>make freeze DATASET={dataset}</code>.
        </div>
      )}
      {(health || healthError) && (
        <main className="content" key={dataset}>
          <div hidden={view.id !== 'ask'}>
            <AskView dataset={dataset} health={health} openPassage={openPassage} attempt={attempt} />
          </div>
          {view.id === 'history' && <HistoryView demo={demo} key={attempt} dataset={dataset} openPassage={openPassage} />}
          {view.id === 'benchmarks' && <BenchmarksView demo={demo} key={attempt} dataset={dataset} openPassage={openPassage} />}
        </main>
      )}
      {evidence && (
        <EvidenceDrawer dataset={dataset} passageId={evidence.id} highlight={evidence.highlight} onClose={closePassage} />
      )}
    </div>
  )
}
