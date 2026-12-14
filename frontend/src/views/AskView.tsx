import { useEffect, useMemo, useRef, useState } from 'react'
import {
  api,
  ARM_HINTS,
  ARM_LABELS,
  ARMS,
  COMPANY_NAMES,
  formatMs,
  formatUsd,
  type AnswerRecord,
  type Company,
  type Dataset,
  type Health,
  type QuestionRow,
} from '../api'
import { companyOf, GraphPaths } from '../components/GraphPaths'
import { ErrorBox, Notice } from '../components/common'
import { preview, usePassages } from '../passages'

interface Props {
  dataset: Dataset
  health: Health | null
  openPassage: (id: string, highlight?: string) => void
}

interface Result {
  answer: AnswerRecord
  placeholder: boolean
  notice?: string
  asked: string
  arm: string
  ms: number
}

const WATCHLIST_KEY = 'crosshold.watchlist'
const GRAPH_ARMS = new Set(['hybrid', 'hybrid_no_walk', 'selfgraph_stock'])

const DEMOS = [
  {
    tag: 'Joint venture',
    question: 'Which partners hold stakes in APLNG alongside ConocoPhillips, and what are their percentages?',
    why: 'One stake edge in the graph, confirmed by three years of filings.',
  },
  {
    tag: 'Cross-company',
    question:
      "What is the total ownership percentage in Sabal Trail Transmission when combining Duke Energy's direct stake and the stake held by a subsidiary of NextEra Energy Resources?",
    why: 'Two filers, one pipeline: the answer needs a passage from each.',
  },
  {
    tag: 'Shared exposure',
    question: "How does Chevron's equity investment in Angola LNG compare with ExxonMobil's operations in Angola?",
    why: 'Same country, different structures, two companies’ 10-Ks.',
  },
]

function loadWatchlist(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(WATCHLIST_KEY) ?? 'null')
    return Array.isArray(saved) ? saved : ['COP', 'CVX', 'XOM', 'DUK', 'NEE']
  } catch {
    return ['COP', 'CVX', 'XOM', 'DUK', 'NEE']
  }
}

function stepsFor(arm: string) {
  return GRAPH_ARMS.has(arm)
    ? ['Finding companies and entities in the question', 'Walking the relationship graph', 'Ranking filing passages', 'Writing a cited answer']
    : ['Embedding the question', 'Searching every filing passage', 'Reranking the best matches', 'Writing a cited answer']
}

export function AskView({ dataset, health, openPassage }: Props) {
  const [companies, setCompanies] = useState<Company[]>([])
  const [companiesError, setCompaniesError] = useState<string | null>(null)
  const [watchlist, setWatchlist] = useState<string[]>(loadWatchlist)
  const [suggestions, setSuggestions] = useState<QuestionRow[]>([])
  const [question, setQuestion] = useState('')
  const [arm, setArm] = useState<string>('hybrid')
  const [compare, setCompare] = useState(false)
  const [baseline, setBaseline] = useState<string>('vector_filtered')
  const [topK, setTopK] = useState(10)
  const [budget, setBudget] = useState(6000)
  const [busy, setBusy] = useState<string[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [results, setResults] = useState<Result[]>([])
  const [copied, setCopied] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)

  const demo = health?.engine.name === 'demo'
  const liveArms = health?.engine?.arms ?? []
  const routed = liveArms.length > 0

  useEffect(() => {
    setCompaniesError(null)
    api
      .companies(dataset)
      .then((body) => setCompanies(body.companies))
      .catch((err: Error) => {
        setCompanies([])
        setCompaniesError(err.message)
      })
  }, [dataset])

  useEffect(() => {
    localStorage.setItem(WATCHLIST_KEY, JSON.stringify(watchlist))
  }, [watchlist])

  // Benchmark questions that name a watchlist company, as starting points.
  useEffect(() => {
    let live = true
    const names = demo ? [''] : watchlist.map((t) => COMPANY_NAMES[t] ?? t).slice(0, 4)
    Promise.all(names.map((name) => api.questions(dataset, { q: name, limit: demo ? 4 : 3 }).catch(() => null))).then((bodies) => {
      if (!live) return
      const seen = new Set<string>()
      const rows: QuestionRow[] = []
      for (const body of bodies)
        for (const row of body?.questions ?? [])
          if (row.question && !seen.has(row.question_id)) {
            seen.add(row.question_id)
            rows.push(row)
          }
      setSuggestions(rows.slice(0, 5))
    })
    return () => {
      live = false
    }
  }, [dataset, watchlist, demo])

  // "/" focuses the question box.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) {
        e.preventDefault()
        box.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // A link such as #/ask?q=...&arm=hybrid&vs=vector_filtered asks on load.
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
    const q = params.get('q')
    const a = params.get('arm') ?? undefined
    const vs = params.get('vs') ?? undefined
    if (a) setArm(a)
    if (vs) {
      setCompare(true)
      setBaseline(vs)
    }
    if (q) ask(q, a, vs ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const toggle = (ticker: string) =>
    setWatchlist((list) => (list.includes(ticker) ? list.filter((t) => t !== ticker) : [...list, ticker]))

  async function ask(text = question, armOverride?: string, vsOverride?: string | null) {
    const q = text.trim()
    if (!q) return
    const main = armOverride ?? arm
    const other = vsOverride !== undefined ? vsOverride : compare ? baseline : null
    const arms = other && other !== main ? [main, other] : [main]
    setQuestion(q)
    setBusy(arms)
    setError(null)
    setResults([])
    try {
      const out = await Promise.all(
        arms.map(async (a) => {
          const started = performance.now()
          const body = await api.ask({ dataset, question: q, arm: a, top_k: topK, token_budget: budget })
          return { answer: body.answer, placeholder: body.placeholder, notice: body.notice, asked: q, arm: a, ms: performance.now() - started }
        }),
      )
      setResults(out)
      const params = new URLSearchParams({ q, arm: main, ...(arms[1] ? { vs: arms[1] } : {}) })
      window.history.replaceState(null, '', `#/ask?${params}`)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(null)
    }
  }

  function copyLink() {
    navigator.clipboard?.writeText(window.location.href).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    })
  }

  const linked = useMemo(() => {
    const touched = new Set<string>()
    for (const r of results)
      for (const path of r.answer.graph_paths)
        for (const hop of path)
          for (const node of [hop.from, hop.to]) {
            const ticker = companyOf(node)
            if (ticker) touched.add(ticker)
          }
    return touched
  }, [results])

  const watched = companies.filter((c) => watchlist.includes(c.company))

  return (
    <div className="ask-layout">
      <aside className="panel watchlist">
        <div className="panel-head">
          <h2>Watchlist</h2>
          <span className="muted small">
            {watchlist.length} of {companies.length}
          </span>
        </div>
        <ErrorBox error={companiesError} />
        <ul className="company-list">
          {companies.map((c) => {
            const on = watchlist.includes(c.company)
            return (
              <li key={c.company}>
                <label
                  className={'company' + (on ? ' on' : '') + (linked.has(c.company) ? ' linked' : '')}
                  title={linked.has(c.company) ? 'On the relationship path of this answer' : undefined}
                >
                  <input type="checkbox" checked={on} onChange={() => toggle(c.company)} />
                  <span className="ticker">{c.company}</span>
                  <span className="name">{COMPANY_NAMES[c.company] ?? ''}</span>
                  <span className="meta" title={c.passages != null ? `${c.passages} passages` : undefined}>
                    {c.fiscal_years.length ? `FY${c.fiscal_years[0] % 100}–${c.fiscal_years[c.fiscal_years.length - 1] % 100}` : ''}
                  </span>
                </label>
              </li>
            )
          })}
        </ul>
        {!demo && suggestions.length > 0 && (
          <>
            <h3 className="subhead">From the benchmark</h3>
            <ul className="suggestions">
              {suggestions.map((s) => (
                <li key={s.question_id}>
                  <button onClick={() => ask(s.question!)} disabled={!!busy} title={s.question!}>
                    <span className="clamp">{s.question}</span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </aside>

      <section className="ask-main">
        {demo ? (
          <section className="panel ask-box">
            <h2>Explore four filing connections</h2>
            <p>Choose a saved question. Answers and paths are curated from 10-K filings. No model runs here.</p>
            {suggestions.map((row) => (
              <button key={row.question_id} className="demo-card" disabled={!!busy}
                onClick={() => ask(row.question!, 'curated', null)}>{row.question}</button>
            ))}
          </section>
        ) : <form
          className="panel ask-box"
          onSubmit={(e) => {
            e.preventDefault()
            ask()
          }}
        >
          <div className="ask-head">
            <label htmlFor="q" className="eyebrow">
              Ask across {watched.length ? watched.map((c) => c.company).join(' · ') : 'every filing'}
            </label>
            <span className="kbd-hint">
              <kbd>/</kbd> focus · <kbd>⌘</kbd>
              <kbd>↵</kbd> ask
            </span>
          </div>
          <textarea
            id="q"
            ref={box}
            rows={2}
            value={question}
            placeholder="Which of these companies hold a stake in the same joint venture?"
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) ask()
            }}
          />
          <div className="ask-controls">
            <div className="arm-picker" role="radiogroup" aria-label="System">
              {ARMS.map((a) => (
                <button
                  type="button"
                  key={a}
                  role="radio"
                  aria-checked={arm === a}
                  className={'arm-chip' + (arm === a ? ' on' : '') + (GRAPH_ARMS.has(a) ? ' graph' : '')}
                  onClick={() => setArm(a)}
                  title={ARM_HINTS[a]}
                >
                  {ARM_LABELS[a]}
                </button>
              ))}
            </div>
            <button type="submit" className="primary ask-btn" disabled={!!busy || !question.trim()}>
              {busy ? 'Tracing…' : compare ? 'Ask both' : 'Ask'}
            </button>
          </div>
          <div className="ask-options">
            <label className="switch">
              <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
              <span className="switch-track" />
              Compare with
            </label>
            <select value={baseline} onChange={(e) => setBaseline(e.target.value)} disabled={!compare} aria-label="Baseline system">
              {ARMS.filter((a) => a !== arm).map((a) => (
                <option key={a} value={a}>
                  {ARM_LABELS[a]}
                </option>
              ))}
            </select>
            <details className="advanced">
              <summary>Context settings</summary>
              <label>
                Passages
                <input type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(Number(e.target.value) || 10)} />
              </label>
              <label>
                Token budget
                <input type="number" min={500} step={500} value={budget} onChange={(e) => setBudget(Number(e.target.value) || 6000)} />
              </label>
            </details>
            {!routed && health && (
              <span className="muted small">This server answers every request with {health.engine.retrieve ?? 'one retriever'}.</span>
            )}
          </div>
        </form>}

        <ErrorBox error={error} />

        {busy && !demo && <Progress arms={busy} />}

        {!demo && !busy && results.length === 0 && !error && <Hero onAsk={(q) => ask(q)} />}

        {!busy && results.length > 0 && (
          <>
            <div className="result-bar">
              <span className="muted small">{results.map((r) => `${ARM_LABELS[r.arm] ?? r.arm} in ${formatMs(r.ms)}`).join(' · ')}</span>
              <button className="text-btn" onClick={copyLink}>
                {copied ? 'Link copied ✓' : 'Copy link to this answer'}
              </button>
            </div>
            <div className={results.length > 1 ? 'compare-grid' : ''}>
              {results.map((r) => (
                <AnswerPanel key={r.arm} dataset={dataset} result={r} compact={results.length > 1} openPassage={(id) => openPassage(id, r.asked)} />
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  )
}

function Hero({ onAsk }: { onAsk: (q: string) => void }) {
  return (
    <div className="hero">
      <div className="hero-copy">
        <h1>Trace what connects the companies you follow.</h1>
        <p>
          Crosshold reads every passage of their 10-K filings into a graph of stakes, segments, instruments and exposures. Ask a question
          and see the path it took and the exact passages it relied on.
        </p>
      </div>
      <div className="demo-cards">
        {DEMOS.map((d) => (
          <button key={d.question} className="demo-card" onClick={() => onAsk(d.question)}>
            <span className="demo-tag">{d.tag}</span>
            <span className="demo-q">{d.question}</span>
            <span className="demo-why">{d.why}</span>
            <span className="demo-go">Ask →</span>
          </button>
        ))}
        <a className="demo-card alt" href="#/history">
          <span className="demo-tag">Over time</span>
          <span className="demo-q">How did Disney describe its segments in each year’s 10-K?</span>
          <span className="demo-why">Disclosures side by side, filing by filing.</span>
          <span className="demo-go">Open history →</span>
        </a>
      </div>
    </div>
  )
}

function Progress({ arms }: { arms: string[] }) {
  const steps = stepsFor(arms[0])
  const [step, setStep] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setStep((s) => Math.min(s + 1, steps.length - 1)), 1100)
    return () => clearInterval(timer)
  }, [steps.length])
  return (
    <div className="panel progress" role="status" aria-live="polite">
      <div className="eyebrow">{arms.map((a) => ARM_LABELS[a] ?? a).join(' vs ')}</div>
      <ol>
        {steps.map((s, i) => (
          <li key={s} className={i < step ? 'done' : i === step ? 'now' : ''}>
            <span className="step-dot" />
            {s}
          </li>
        ))}
      </ol>
      <div className="skeleton">
        <span style={{ width: '92%' }} />
        <span style={{ width: '78%' }} />
        <span style={{ width: '64%' }} />
      </div>
    </div>
  )
}

function AnswerPanel({
  dataset,
  result,
  compact,
  openPassage,
}: {
  dataset: Dataset
  result: Result
  compact: boolean
  openPassage: (id: string) => void
}) {
  const { answer } = result
  const cited = useMemo(() => new Set(answer.citations), [answer])
  const onPath = useMemo(() => new Set(answer.graph_paths.flat().map((h) => h.passage_id)), [answer])
  // Cited passages first, in citation order, then the rest as retrieved.
  const order = useMemo(() => [...answer.citations, ...answer.passage_ids.filter((id) => !cited.has(id))], [answer, cited])
  const shown = order.slice(0, compact ? 6 : 10)
  const passages = usePassages(dataset, shown)
  const [hovered, setHovered] = useState<string[] | null>(null)
  const [hoverRow, setHoverRow] = useState<string | null>(null)
  const page = (id: string) => id.match(/page_(\d+)/)?.[1] ?? '?'

  return (
    <div className="answer-stack">
      <Notice placeholder={result.placeholder} notice={result.notice} />
      <article className="panel answer">
        <div className="answer-head">
          <span className={'system-badge' + (GRAPH_ARMS.has(answer.arm) ? ' graph' : '')}>{ARM_LABELS[answer.arm] ?? answer.arm}</span>
          <span className="muted small">
            {formatMs(answer.latency_ms)} · {formatUsd(answer.cost_usd)} list price · {answer.input_tokens.toLocaleString()} tokens read
          </span>
        </div>
        <p className="answer-text">{answer.answer || <span className="muted">No answer.</span>}</p>
        {answer.citations.length > 0 && (
          <div className="cite-row">
            <span className="muted small">Sources</span>
            {answer.citations.map((id, i) => {
              const p = passages[id]
              return (
                <button
                  key={id}
                  className="cite-chip"
                  onClick={() => openPassage(id)}
                  onMouseEnter={() => setHoverRow(id)}
                  onMouseLeave={() => setHoverRow(null)}
                  title={id}
                >
                  <b>{i + 1}</b>
                  {p && id.includes('page_') ? `${p.company} FY${p.fiscal_year} · p.${page(id)}` : id.split('|')[0]}
                </button>
              )
            })}
          </div>
        )}
        {answer.explanation && (
          <details className="explanation" open={!compact}>
            <summary>How the answer was reached</summary>
            <p>{answer.explanation}</p>
          </details>
        )}
      </article>

      <section className="panel">
        <div className="panel-head">
          <h2>Relationship path</h2>
          {answer.graph_paths.length > 0 && <span className="muted small">hover an edge to light up its passages</span>}
        </div>
        <GraphPaths
          paths={answer.graph_paths}
          onOpenPassage={openPassage}
          cited={cited}
          highlight={hoverRow}
          onHoverPassages={setHovered}
          compact={compact}
        />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Evidence</h2>
          <span className="muted small">
            {answer.citations.length} cited of {answer.passage_ids.length} read
          </span>
        </div>
        <ol className="evidence-cards">
          {shown.map((id) => {
            const p = passages[id]
            const n = answer.citations.indexOf(id) + 1
            const lit = hovered?.includes(id) || hoverRow === id
            return (
              <li key={id} className={(n ? 'cited' : '') + (lit ? ' lit' : '')} onMouseEnter={() => setHoverRow(id)} onMouseLeave={() => setHoverRow(null)}>
                <button className="evidence-card" onClick={() => openPassage(id)}>
                  <span className="evidence-meta">
                    {n ? <span className="cite-num">{n}</span> : <span className="cite-num ghost">·</span>}
                    <span className="co">{p ? (COMPANY_NAMES[p.company] ?? p.company) : id.split('_')[0]}</span>
                    <span className="muted small">
                      {p ? `${p.filing_type ?? ''} FY${p.fiscal_year} · ` : ''}page {page(id)}
                    </span>
                    {onPath.has(id) && <span className="badge path">on graph path</span>}
                    {!answer.passage_ids.includes(id) && <span className="badge warn">cited, not retrieved</span>}
                  </span>
                  <span className="evidence-text">
                    {p === undefined ? <span className="shimmer" /> : p === null ? id : preview(p.text, compact ? 150 : 240)}
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      </section>
    </div>
  )
}
