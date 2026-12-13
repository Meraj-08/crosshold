import { useEffect, useMemo, useState } from 'react'
import {
  api,
  ARM_LABELS,
  ARMS,
  COMPANY_NAMES,
  formatMs,
  formatUsd,
  shortPassage,
  type AnswerRecord,
  type Company,
  type Dataset,
  type QuestionRow,
} from '../api'
import { GraphPaths } from '../components/GraphPaths'
import { Empty, ErrorBox, Notice, Spinner, Stat } from '../components/common'

interface Props {
  dataset: Dataset
  openPassage: (id: string, highlight?: string) => void
}

const WATCHLIST_KEY = 'crosshold.watchlist'

function loadWatchlist(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(WATCHLIST_KEY) ?? 'null')
    return Array.isArray(saved) ? saved : ['CVX', 'XOM', 'DUK', 'NEE']
  } catch {
    return ['CVX', 'XOM', 'DUK', 'NEE']
  }
}

export function AskView({ dataset, openPassage }: Props) {
  const [companies, setCompanies] = useState<Company[]>([])
  const [companiesError, setCompaniesError] = useState<string | null>(null)
  const [watchlist, setWatchlist] = useState<string[]>(loadWatchlist)
  const [suggestions, setSuggestions] = useState<QuestionRow[]>([])
  const [question, setQuestion] = useState('')
  const [arm, setArm] = useState<string>('hybrid')
  const [topK, setTopK] = useState(10)
  const [budget, setBudget] = useState(6000)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<{ answer: AnswerRecord; placeholder: boolean; notice?: string; asked: string } | null>(null)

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
    const names = watchlist.map((t) => COMPANY_NAMES[t] ?? t).slice(0, 4)
    Promise.all(names.map((name) => api.questions(dataset, { q: name, limit: 4 }).catch(() => null)))
      .then((bodies) => {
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
  }, [dataset, watchlist])

  // A link such as #/ask?q=...&arm=vector_filtered asks on load (demo scripts, shared links).
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
    const q = params.get('q')
    if (params.get('arm')) setArm(params.get('arm')!)
    if (q) ask(q, params.get('arm') ?? undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const toggle = (ticker: string) =>
    setWatchlist((list) => (list.includes(ticker) ? list.filter((t) => t !== ticker) : [...list, ticker]))

  async function ask(text = question, armOverride?: string) {
    const q = text.trim()
    if (!q) return
    setQuestion(q)
    setBusy(true)
    setError(null)
    try {
      const body = await api.ask({ dataset, question: q, arm: armOverride ?? arm, top_k: topK, token_budget: budget })
      setResult({ answer: body.answer, placeholder: body.placeholder, notice: body.notice, asked: q })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const cited = useMemo(() => new Set(result?.answer.citations ?? []), [result])
  const watched = companies.filter((c) => watchlist.includes(c.company))
  const linked = useMemo(() => {
    const touched = new Set<string>()
    for (const path of result?.answer.graph_paths ?? []) for (const hop of path) [hop.from, hop.to].forEach((n) => touched.add(n))
    return touched
  }, [result])

  return (
    <div className="ask-layout">
      <aside className="panel watchlist">
        <div className="panel-head">
          <h2>Watchlist</h2>
          <span className="muted small">{watchlist.length} of {companies.length}</span>
        </div>
        <ErrorBox error={companiesError} />
        <ul className="company-list">
          {companies.map((c) => {
            const on = watchlist.includes(c.company)
            return (
              <li key={c.company}>
                <label className={'company' + (on ? ' on' : '') + (linked.has(c.company) ? ' linked' : '')}>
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
        {suggestions.length > 0 && (
          <>
            <h3 className="subhead">Try a benchmark question</h3>
            <ul className="suggestions">
              {suggestions.map((s) => (
                <li key={s.question_id}>
                  <button onClick={() => ask(s.question!)} disabled={busy} title={s.question!}>
                    <span className="clamp">{s.question}</span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </aside>

      <section className="ask-main">
        <form
          className="panel ask-box"
          onSubmit={(e) => {
            e.preventDefault()
            ask()
          }}
        >
          <label htmlFor="q" className="eyebrow">
            Ask across {watched.length ? watched.map((c) => c.company).join(', ') : 'the corpus'}
          </label>
          <textarea
            id="q"
            rows={3}
            value={question}
            placeholder="Which of these companies hold a stake in the same joint venture?"
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) ask()
            }}
          />
          <div className="ask-controls">
            <label>
              System
              <select value={arm} onChange={(e) => setArm(e.target.value)}>
                {ARMS.map((a) => (
                  <option key={a} value={a}>
                    {ARM_LABELS[a]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Passages
              <input type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(Number(e.target.value) || 10)} />
            </label>
            <label>
              Token budget
              <input type="number" min={500} step={500} value={budget} onChange={(e) => setBudget(Number(e.target.value) || 6000)} />
            </label>
            <button type="submit" className="primary" disabled={busy || !question.trim()}>
              {busy ? <Spinner label="Tracing" /> : 'Ask'}
            </button>
          </div>
        </form>

        <ErrorBox error={error} />

        {!result && !busy && (
          <Empty>
            Ask a question that spans companies or years. The answer comes with the relationship path it followed and the
            filing passages it relied on.
          </Empty>
        )}

        {result && (
          <AnswerPanel result={result} cited={cited} openPassage={(id) => openPassage(id, result.asked)} requestedArm={arm} />
        )}
      </section>
    </div>
  )
}

function AnswerPanel({
  result,
  cited,
  openPassage,
  requestedArm,
}: {
  result: { answer: AnswerRecord; placeholder: boolean; notice?: string; asked: string }
  cited: Set<string>
  openPassage: (id: string) => void
  requestedArm: string
}) {
  const { answer } = result
  return (
    <div className="answer-stack">
      <Notice placeholder={result.placeholder} notice={result.notice} />
      <article className="panel answer">
        <div className="eyebrow">
          Answer · {ARM_LABELS[answer.arm] ?? answer.arm}
          {answer.arm !== requestedArm && !result.placeholder && (
            <span className="muted"> (the server answers with its configured system; {ARM_LABELS[requestedArm]} was requested)</span>
          )}
        </div>
        <p className="answer-text">{answer.answer || <span className="muted">No answer.</span>}</p>
        {answer.explanation && <p className="explanation">{answer.explanation}</p>}
        <div className="stats">
          <Stat label="cost" value={formatUsd(answer.cost_usd)} />
          <Stat label="latency" value={formatMs(answer.latency_ms)} />
          <Stat label="tokens in / out" value={`${answer.input_tokens.toLocaleString()} / ${answer.output_tokens.toLocaleString()}`} />
          <Stat label="passages cited" value={`${answer.citations.length} of ${answer.passage_ids.length}`} />
        </div>
      </article>

      <section className="panel">
        <div className="panel-head">
          <h2>How it got there</h2>
          <span className="muted small">click a relationship to open the passage behind it</span>
        </div>
        <GraphPaths paths={answer.graph_paths} onOpenPassage={openPassage} cited={cited} />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Evidence</h2>
          <span className="muted small">ranked as retrieved; cited passages marked</span>
        </div>
        <ol className="evidence-list">
          {answer.passage_ids.map((id, i) => (
            <li key={id} className={cited.has(id) ? 'cited' : ''}>
              <span className="rank">{i + 1}</span>
              <button className="link" onClick={() => openPassage(id)}>
                {shortPassage(id)}
              </button>
              {cited.has(id) && <span className="badge">cited</span>}
              <code className="pid small">{id}</code>
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
