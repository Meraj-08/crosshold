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
          <a className="brand" href="#/" aria-label="Crosshold home">
            <img src="/favicon.svg" alt="" width="26" height="26" />
            <span>Crosshold</span>
          </a>
          <nav className="views" aria-label="Workspace">
            {VIEWS.map(({ id, label, icon: Icon }) => (
              <a key={id} href={'#/' + id} aria-current={id === view.id ? 'page' : undefined}>
                <Icon size={16} />
                <span>{label}</span>
              </a>
            ))}
          </nav>
          <div className="topbar-right">
            <label className="dataset" title={locked ? 'The saved demo covers FinMultiHopQA only' : 'Dataset'}>
              <Database size={14} />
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
                <RefreshCw size={13} />
                Retry API
              </button>
            ) : (
              <span
                className={'engine ' + (engine?.placeholder ? 'placeholder' : engine ? 'live' : '')}
                title={[engine?.name, engine?.model, engine?.retrieve].filter(Boolean).join(' · ')}
              >
                <span className="engine-dot" />
                <span className="engine-label">
                  {!engine
                    ? 'Connecting'
                    : demo
                      ? (view.id === 'ask' ? 'Saved examples available' : 'Saved demo')
                      : engine.placeholder
                        ? 'Demo mode'
                        : engine.mode === 'replay'
                          ? 'Replay'
                          : 'Live'}
                </span>
              </span>
            )}
          </div>
        </div>
      </header>
      {info?.corpus_passages === null && (
        <div className="banner">
          <span>
            Filing data unavailable. Rebuild with <code>make freeze DATASET={dataset}</code>.
          </span>
        </div>
      )}
      <main className="content" key={dataset}>
        {!health && !healthError ? (
          <div className="boot" role="status">
            <span className="boot-mark" aria-hidden>
              <img src="/favicon.svg" alt="" width="40" height="40" />
            </span>
            Connecting to the filings…
          </div>
        ) : (
          <>
            <div hidden={view.id !== 'ask'}>
              <AskView dataset={dataset} health={health} openPassage={openPassage} attempt={attempt} />
            </div>
            {view.id === 'history' && <HistoryView demo={demo} key={attempt} dataset={dataset} openPassage={openPassage} />}
            {view.id === 'benchmarks' && (
              <BenchmarksView demo={demo} key={attempt} dataset={dataset} openPassage={openPassage} />
            )}
          </>
        )}
      </main>
      <footer className="app-foot">
        <div className="foot-inner">
          <a className="brand small" href="#/">
            <img src="/favicon.svg" alt="" width="20" height="20" />
            Crosshold
          </a>
          <nav aria-label="Footer">
            {VIEWS.map(({ id, label }, i) => (
              <a key={id} href={'#/' + id}>
                <span>[{i + 1}]</span>
                {label}
              </a>
            ))}
            <a href="https://github.com/Meraj-08/crosshold" target="_blank" rel="noreferrer">
              <span>[4]</span>
              GitHub
            </a>
          </nav>
          <p>A research tool, not investment advice. Every claim links to the filing passage behind it.</p>
        </div>
      </footer>
      {evidence && (
        <EvidenceDrawer dataset={dataset} passageId={evidence.id} highlight={evidence.highlight} onClose={closePassage} />
      )}
    </div>
  )
}
