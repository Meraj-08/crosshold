import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Bookmark,
  Building2,
  ChevronDown,
  CirclePlus,
  Copy,
  FileText,
  Globe2,
  Handshake,
  Layers,
  Network,
  Plus,
  Search,
  SlidersHorizontal,
  TrendingUp,
  X,
} from 'lucide-react'
import {
  api,
  isStaticDemo,
  companyOf,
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
  type Passage,
} from '../api'
import { LiveAsk } from './LiveAsk'
import { GraphPaths } from '../components/GraphPaths'
import { ErrorBox, Mark, Notice, PageHead, Spinner } from '../components/common'
import { CompanyMark } from '../components/CompanyMark'
import { QuestionLibrary } from '../components/QuestionLibrary'
import { preview, usePassages } from '../passages'

interface Props {
  dataset: Dataset
  health: Health | null
  attempt: number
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

const GRAPH_ARMS = new Set(['hybrid', 'hybrid_no_walk', 'selfgraph_stock'])
const defaults = {
  finmultihopqa: ['COP', 'CVX', 'XOM', 'DUK', 'NEE'],
  finrate: ['PSX', 'VLO', 'FIGS', 'RL', 'VFC'],
}
const examples = {
  finmultihopqa: [
    {
      title: 'Joint ventures',
      icon: Handshake,
      tickers: ['COP'],
      question: 'Which partners hold stakes in APLNG alongside ConocoPhillips, and what are their percentages?',
    },
    {
      title: 'Ownership',
      icon: Building2,
      tickers: ['DUK', 'NEE'],
      question: 'How much of Sabal Trail Transmission do Duke Energy and NextEra Energy own together?',
    },
    {
      title: 'Shared exposure',
      icon: Globe2,
      tickers: ['CVX', 'XOM'],
      question: "How does Chevron's equity investment in Angola LNG compare with ExxonMobil's operations in Angola?",
    },
    {
      title: 'Year over year',
      icon: TrendingUp,
      tickers: ['DIS'],
      question: 'How did Disney’s reporting segments change between its 2022 and 2024 annual filings?',
    },
  ],
  finrate: [
    {
      title: 'Acquisitions',
      icon: Handshake,
      tickers: ['PSX'],
      question: 'How did Phillips 66 plan to fund its merger with DCP Midstream in 2023?',
    },
    {
      title: 'Share repurchases',
      icon: Building2,
      tickers: ['VLO'],
      question: 'How much did Valero Energy spend on share repurchases in the fourth quarter of 2024?',
    },
    {
      title: 'Risk factors',
      icon: Globe2,
      tickers: ['RL'],
      question: 'Which operational risks did Ralph Lauren report during the pandemic in 2021?',
    },
    {
      title: 'Year over year',
      icon: TrendingUp,
      tickers: ['FIGS', 'VFC'],
      question: 'How did FIGS and VF Corporation describe changes in inventory in their annual filings?',
    },
  ],
}

function loadWatchlist(dataset: Dataset, key: string) {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null')
    if (Array.isArray(saved)) return saved.filter((t) => typeof t === 'string') as string[]
  } catch {
    /* Use the default list if storage is unavailable. */
  }
  return defaults[dataset]
}

function linkSettings() {
  const params = new URLSearchParams(location.hash.startsWith('#/ask?') ? location.hash.split('?')[1] : '')
  const arm = ARMS.find((a) => a === params.get('arm')) ?? 'hybrid'
  const vs = ARMS.find((a) => a === params.get('vs') && a !== arm)
  const top = Number(params.get('k'))
  const tokens = Number(params.get('tokens'))
  return {
    arm,
    vs,
    question: params.get('q') ?? '',
    topK: Number.isInteger(top) && top >= 1 && top <= 50 ? top : 10,
    budget: Number.isSafeInteger(tokens) && tokens >= 1 ? tokens : 6000,
  }
}

export function AskView({ dataset, health, openPassage, attempt }: Props) {
  const watchKey = dataset === 'finrate' ? 'crosshold.watchlist.finrate' : 'crosshold.watchlist'
  const [initial] = useState(linkSettings)
  const [companies, setCompanies] = useState<Company[]>([])
  const [companiesError, setCompaniesError] = useState('')
  const [retry, setRetry] = useState(0)
  const [watchlist, setWatchlist] = useState<string[]>(() => loadWatchlist(dataset, watchKey))
  const [expanded, setExpanded] = useState(false)
  const [library, setLibrary] = useState(false)
  const [question, setQuestion] = useState(initial.question)
  const [arm, setArm] = useState<string>(initial.arm)
  const [compare, setCompare] = useState(!!initial.vs)
  const [baseline, setBaseline] = useState<string>(initial.vs ?? (arm === 'vector_filtered' ? 'hybrid' : 'vector_filtered'))
  const [topK, setTopK] = useState(String(initial.topK))
  const [budget, setBudget] = useState(String(initial.budget))
  const [settings, setSettings] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [results, setResults] = useState<Result[]>([])
  const [share, setShare] = useState('')
  const [copyStatus, setCopyStatus] = useState('')
  const box = useRef<HTMLTextAreaElement>(null)
  const running = useRef(false)
  const engine = health?.engine
  const demo = engine?.name === 'demo'
  const [saved, setSaved] = useState<string[]>([])
  useEffect(() => {
    if (demo)
      api
        .questions(dataset, { limit: 4 })
        .then((body) => setSaved(body.questions.flatMap((row) => (row.question ? [row.question] : []))))
        .catch((err) => setError(err.message))
  }, [demo, dataset])
  const single = engine && !engine.arms?.length
  const watched = companies.filter((c) => watchlist.includes(c.company))
  const all = companies.length === watched.length
  const selected = watched.map((c) => COMPANY_NAMES[c.company] ?? c.company)
  const missingNames = selected.filter((name) => !question.toLowerCase().includes(name.toLowerCase()))
  const years = companies.flatMap((c) => c.fiscal_years).filter((year) => year != null)
  const filings = companies.reduce((sum, c) => sum + c.filings.length, 0)

  useEffect(() => {
    let active = true
    api
      .companies(dataset)
      .then((body) => {
        if (active) {
          setCompaniesError('')
          setCompanies(body.companies)
        }
      })
      .catch((err) => {
        if (active) setCompaniesError(err.message)
      })
    return () => {
      active = false
    }
  }, [dataset, attempt, retry])

  useEffect(() => {
    localStorage.setItem(watchKey, JSON.stringify(watchlist))
  }, [watchKey, watchlist])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (
        e.key === '/' &&
        box.current?.offsetWidth &&
        !document.querySelector('dialog[open]') &&
        !['INPUT', 'TEXTAREA', 'SELECT'].includes((e.target as HTMLElement).tagName)
      ) {
        e.preventDefault()
        box.current.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const openSharedQuestion = useEffectEvent(() => {
    if (initial.question) ask()
  })
  useEffect(() => {
    openSharedQuestion()
  }, [])

  async function ask(text = question) {
    const q = text.trim()
    if (!q || running.current) return
    setQuestion(q)
    const arms = demo ? ['curated'] : compare && !single ? [arm, baseline] : [arm]
    running.current = true
    setBusy(true)
    setError('')
    setResults([])
    setCopyStatus('')
    setSettings(false)
    const params = new URLSearchParams({ dataset, q, arm, k: topK, tokens: budget, ...(arms[1] ? { vs: baseline } : {}) })
    const url = new URL(location.href)
    url.hash = '/ask?' + params
    setShare(url.href)
    window.history.replaceState(null, '', url)
    const replies = await Promise.allSettled(
      arms.map(async (system) => {
        const started = performance.now()
        const body = await api.ask({ dataset, question: q, arm: system, top_k: Number(topK), token_budget: Number(budget) })
        return { ...body, asked: q, arm: system, ms: performance.now() - started }
      }),
    )
    setResults(replies.flatMap((r) => (r.status === 'fulfilled' ? [r.value] : [])))
    setError(
      replies.flatMap((r, i) => (r.status === 'rejected' ? [ARM_LABELS[arms[i]] + ' — ' + r.reason.message] : [])).join(' '),
    )
    setBusy(false)
    running.current = false
  }

  function draft(text: string) {
    setQuestion(text)
    setResults([])
    setError('')
    window.history.replaceState(null, '', '#/ask')
    requestAnimationFrame(() => {
      box.current?.focus()
      box.current?.scrollIntoView({ block: 'nearest' })
    })
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(share)
      setCopyStatus('Link copied')
    } catch {
      setCopyStatus('Select link')
    }
    setTimeout(() => setCopyStatus(''), 4000)
  }

  // Saved graph labels can name subsidiaries. The filing identifies the listed company.
  const demoSources = usePassages(dataset, demo ? results.flatMap(r => r.answer.graph_paths.flat().map(h => h.passage_id)) : [])
  const linked = useMemo(() => {
    const touched = new Set<string>()
    for (const r of results)
      for (const hop of r.answer.graph_paths.flat()) {
        const source = demoSources[hop.passage_id]
        if (source) touched.add(source.company)
        for (const node of [hop.from, hop.to]) {
          const ticker = companyOf(node)
          if (ticker) touched.add(ticker)
        }
      }
    return touched
  }, [results, demoSources])

  return (
    <div className="ask-page">
      {demo ? (
        <PageHead
          eyebrow="Research"
          title={
            <>
              Follow a question <Mark>through the filings</Mark>.
            </>
          }
          lede="Explore Crosshold’s saved answers, relationship paths and filing summaries."
        />
      ) : (
        <PageHead
          eyebrow="Research"
          title={
            <>
              Ask across <Mark>every filing</Mark>.
            </>
          }
          lede="Crosshold links companies, assets and deals in SEC filings, then answers with a cited passage for every claim."
        />
      )}
      <div className="ask-layout">
        <aside className={'watchlist panel' + (expanded ? ' expanded' : '')}>
          <div className="watch-head">
            <span className="watch-icon">
              <Bookmark size={16} />
            </span>
            <h2>Watchlist</h2>
            <span className="count">{watched.length}</span>
            <button
              className="text-btn bulk"
              disabled={!companies.length}
              onClick={() => setWatchlist(all ? [] : companies.map((c) => c.company))}
            >
              {all ? 'Clear all' : 'Select all'}
            </button>
            <button className="text-btn expand" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
              {expanded ? 'Done' : 'Edit'} <ChevronDown size={15} />
            </button>
          </div>
          <div className="watch-body">
            <div className="watch-caption">{demo ? 'Companies on the answer path are marked below.' : 'Select companies to add to your question.'}</div>
            {companiesError ? (
              <div className="watch-error">
                Couldn’t load companies.{' '}
                <button className="text-btn" onClick={() => setRetry((n) => n + 1)}>
                  Retry
                </button>
              </div>
            ) : !companies.length ? (
              <Spinner label="Loading companies" />
            ) : null}
            <ul className="company-list">
              {companies.map((c) => {
                const ticker = c.company
                const on = watchlist.includes(ticker)
                return (
                  <li key={ticker}>
                    <label className={'company-row' + (linked.has(ticker) ? ' linked' : '')}>
                      <CompanyMark ticker={ticker} />
                      <span className="name">
                        {COMPANY_NAMES[ticker] ?? ticker}
                        <span className="ticker">
                          {ticker}
                          {linked.has(ticker) && ' · On path'}
                        </span>
                      </span>
                      <input
                        type="checkbox"
                        checked={on}
                        onChange={() => setWatchlist((list) => (on ? list.filter((t) => t !== ticker) : [...list, ticker]))}
                      />
                    </label>
                  </li>
                )
              })}
            </ul>
            {!demo && (
              <button
                className="insert-btn"
                disabled={!missingNames.length || busy}
                onClick={() => {
                  const names = new Intl.ListFormat('en').format(missingNames)
                  draft(question.trim() ? question.trim() + ' (' + names + ')' : 'For ' + names + ', ')
                  setExpanded(false)
                }}
              >
                <CirclePlus size={16} />
                Add to question
              </button>
            )}
          </div>
          {!!filings && (
            <div className="coverage">
              <FileText size={15} />
              {filings.toLocaleString()} filings{' '}
              {years.length > 0 && (
                <>
                  {' '}
                  · {Math.min(...years)}–{Math.max(...years)}
                </>
              )}
            </div>
          )}
        </aside>

        <section className="ask-main">
          {demo ? (
            <>
              {isStaticDemo && dataset === 'finmultihopqa' && <LiveAsk />}
              <div className="suggest-head">
                <h2>Recorded demo</h2>
                <span className="muted small">Saved examples · no new answers computed</span>
              </div>
              {isStaticDemo && <p className="muted small">
                Curated by Crosshold · Snapshot committed 14 December 2026 ·{' '}
                <a href="https://github.com/Meraj-08/crosshold/blob/781c2aaab3a397f6aaaec6db0d6c7217d7e7e21c/frontend/src/demo.json">781c2aa</a>
              </p>}
              <div className="demo-cards saved">
                {saved.map((q, i) => (
                  <button key={q} className="demo-card" aria-pressed={q === question} disabled={busy} onClick={() => ask(q)}>
                    <span className="demo-tag">
                      <span className="demo-num">[{i + 1}]</span>
                      {q === question && results.length > 0 ? 'Saved example · showing below' : 'Saved example'}
                      <ArrowUpRight size={17} />
                    </span>
                    <span className="demo-q">{q}</span>
                  </button>
                ))}
              </div>
            </>
          ) : (
            <>
              <form
                className="ask-box"
                onSubmit={(e) => {
                  e.preventDefault()
                  ask()
                }}
              >
                <div className="entry">
                  <textarea
                    id="q"
                    ref={box}
                    rows={3}
                    aria-label="Research question"
                    value={question}
                    readOnly={busy}
                    placeholder="Ask a question about companies, filings, or shared exposures…"
                    onChange={(e) => setQuestion(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                        e.preventDefault()
                        e.currentTarget.form?.requestSubmit()
                      }
                    }}
                  />
                  {!question ? (
                    <kbd title="Press / to focus">/</kbd>
                  ) : (
                    !busy && (
                      <button className="icon-btn" type="button" aria-label="Clear question" onClick={() => draft('')}>
                        <X size={17} />
                      </button>
                    )
                  )}
                </div>
                <div className="ask-controls">
                  <label className="system-select" title={single ? engine?.retrieve : ARM_HINTS[arm]}>
                    <Network size={16} />
                    {single ? (
                      <span>{engine?.placeholder ? 'Demo engine' : 'Default search'}</span>
                    ) : (
                      <select
                        aria-label="Search system"
                        value={arm}
                        disabled={busy}
                        onChange={(e) => {
                          if (e.target.value === baseline) setBaseline(arm)
                          setArm(e.target.value)
                        }}
                      >
                        {ARMS.map((a) => (
                          <option key={a} value={a}>
                            {ARM_LABELS[a]}
                          </option>
                        ))}
                      </select>
                    )}
                  </label>
                  {!single && (
                    <label className="switch">
                      <input type="checkbox" checked={compare} disabled={busy} onChange={(e) => setCompare(e.target.checked)} />
                      <span className="switch-track" />
                      Compare
                    </label>
                  )}
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Search settings"
                    title="Search settings"
                    aria-expanded={settings}
                    onClick={(e) => {
                      if (!settings || e.currentTarget.form?.reportValidity()) setSettings(!settings)
                    }}
                  >
                    <SlidersHorizontal size={17} />
                  </button>
                  <button
                    type="submit"
                    className="primary ask-btn"
                    title="Ask (⌘ or Ctrl + Enter)"
                    disabled={busy || !question.trim()}
                  >
                    {busy ? 'Searching…' : compare && !single ? 'Ask both' : 'Ask'}
                    <ArrowRight size={17} />
                  </button>
                </div>
                {((compare && !single) || settings) && (
                  <div className="ask-options">
                    {compare && !single && (
                      <label>
                        Compare with
                        <select value={baseline} onChange={(e) => setBaseline(e.target.value)} disabled={busy}>
                          {ARMS.filter((a) => a !== arm).map((a) => (
                            <option key={a} value={a}>
                              {ARM_LABELS[a]}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    <div hidden={!settings} className="limits">
                      <label>
                        Passages
                        <input
                          type="number"
                          min="1"
                          max="50"
                          required
                          disabled={busy}
                          value={topK}
                          onChange={(e) => setTopK(e.target.value)}
                          onInvalid={() => setSettings(true)}
                        />
                      </label>
                      <label>
                        Token budget
                        <input
                          type="number"
                          min="1"
                          required
                          disabled={busy}
                          value={budget}
                          onChange={(e) => setBudget(e.target.value)}
                          onInvalid={() => setSettings(true)}
                        />
                      </label>
                      <button
                        className="text-btn"
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          setTopK('10')
                          setBudget('6000')
                        }}
                      >
                        Reset
                      </button>
                    </div>
                    {settings && (
                      <span className="muted small">{single ? (engine.retrieve ?? 'Sample answers only') : ARM_HINTS[arm]}</span>
                    )}
                  </div>
                )}
              </form>
            </>
          )}
          <ErrorBox error={error} />
          {busy && !demo && (
            <div className="panel progress" role="status">
              <span className="progress-bar" aria-hidden />
              <Spinner label="Searching filings and preparing citations" />
              <div className="skeleton">
                <span />
                <span />
                <span />
              </div>
              <div className="skeleton-chips" aria-hidden>
                <span />
                <span />
              </div>
            </div>
          )}
          {!demo && !busy && results.length === 0 && (
            <>
              <div className="suggest-head">
                <h2>Suggested questions</h2>
                <button className="text-btn" onClick={() => setLibrary(true)}>
                  <Search size={15} />
                  Browse questions
                </button>
              </div>
              <div className="demo-cards">
                {examples[dataset].map(({ title, icon: Icon, tickers, question: sample }) => (
                  <button key={title} className="demo-card" onClick={() => draft(sample)}>
                    <span className="demo-tag">
                      <span>
                        <Icon size={18} />
                      </span>
                      {title}
                      <ArrowUpRight size={17} />
                    </span>
                    <span className="demo-q">{sample}</span>
                    <span className="tickers">
                      {tickers.map((t) => (
                        <span key={t}>{t}</span>
                      ))}
                    </span>
                  </button>
                ))}
              </div>
              {library && (
                <QuestionLibrary
                  dataset={dataset}
                  tickers={watched.map((c) => c.company)}
                  close={() => setLibrary(false)}
                  onPick={draft}
                />
              )}
            </>
          )}
          {!!results.length && (
            <>
              <div className="result-bar" role="status">
                <h2>
                  <span className="result-icon">
                    <Layers size={15} />
                  </span>
                  {demo ? 'Saved answer' : results.length === 2 ? 'Comparison' : 'Answer'}
                </h2>
                <button className="text-btn" onClick={copyLink}>
                  <Copy size={15} />
                  {copyStatus || 'Copy link'}
                </button>
                <button className="text-btn" onClick={() => draft('')}>
                  <Plus size={16} />
                  {demo ? 'Clear saved answer' : 'New question'}
                </button>
              </div>
              {copyStatus === 'Select link' && (
                <input aria-label="Answer link" readOnly value={share} onFocus={(e) => e.target.select()} autoFocus />
              )}
              {(demo || question.trim() !== results[0].asked) && <p className="asked">“{results[0].asked}”</p>}
              <div className={results.length > 1 ? 'compare-grid' : ''}>
                {results.map((r) => (
                  <AnswerPanel
                    key={r.arm}
                    dataset={dataset}
                    result={r}
                    compact={results.length > 1}
                    openPassage={(id) => openPassage(id, r.asked)}
                  />
                ))}
              </div>
            </>
          )}
        </section>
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
  const [expanded, setExpanded] = useState(false)
  const limit = Math.max(cited.size, compact ? 3 : 4)
  const shown = expanded ? order : order.slice(0, limit)
  const passages = usePassages(dataset, shown)
  const [hovered, setHovered] = useState<string[] | null>(null)
  const [hoverRow, setHoverRow] = useState<string | null>(null)
  function reference(id: string, passage: Passage) {
    const page = id.match(/page_(\d+)/)?.[1]
    return [passage.filing_type, passage.fiscal_year ?? passage.filing_date, page && 'p.' + page].filter(Boolean).join(' · ')
  }

  return (
    <div className="answer-stack">
      <Notice placeholder={result.placeholder} notice={result.notice} />
      <article className="panel answer">
        <div className="answer-head">
          <span className={'system-badge' + (GRAPH_ARMS.has(answer.arm) ? ' graph' : '')}>
            {ARM_LABELS[answer.arm] ?? answer.arm}
          </span>
          {answer.arm !== 'curated' && <span className="answer-meta">
            <span title="Time to answer">{formatMs(result.ms)}</span>
            <span title="List price of the model call">{formatUsd(answer.cost_usd)}</span>
            <span title="Tokens read">{answer.input_tokens.toLocaleString()} tok</span>
          </span>}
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
                  {p ? p.company + ' ' + reference(id, p) : id.split('|')[0]}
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

      {answer.graph_paths.some((path) => path.length) && (
        <section className="panel">
          <div className="panel-head">
            <h2>
              <Network size={16} /> Relationship path
            </h2>
            <span className="muted small">Select a relationship to read its source</span>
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
      )}

      <section className="panel">
        <div className="panel-head">
          <h2>
            <FileText size={16} /> Evidence
          </h2>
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
              <li
                key={id}
                className={(n ? 'cited' : '') + (lit ? ' lit' : '')}
                onMouseEnter={() => setHoverRow(id)}
                onMouseLeave={() => setHoverRow(null)}
              >
                <button className="evidence-card" onClick={() => openPassage(id)}>
                  <span className="evidence-meta">
                    {n ? <span className="cite-num">{n}</span> : <span className="cite-num ghost">·</span>}
                    {p && <CompanyMark ticker={p.company} />}
                    <span className="co">{p ? (COMPANY_NAMES[p.company] ?? p.company) : id.split('_')[0]}</span>
                    <span className="muted small">{p && reference(id, p)}</span>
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
        {order.length > limit && (
          <button className="text-btn evidence-more" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Show fewer passages' : 'Show all ' + order.length + ' passages'}
          </button>
        )}
      </section>
    </div>
  )
}
