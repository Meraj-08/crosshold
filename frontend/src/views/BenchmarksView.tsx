import { useEffect, useMemo, useState } from 'react'
import {
  api,
  armLabel,
  formatMs,
  formatUsd,
  shortPassage,
  type AnswerRecord,
  type BenchmarkResult,
  type BenchmarkSummary,
  type Dataset,
  type PairedStat,
  type QuestionRow,
  type Stat,
} from '../api'
import { GraphPaths } from '../components/GraphPaths'
import { Empty, ErrorBox, Notice, Spinner } from '../components/common'

interface Props {
  demo?: boolean
  dataset: Dataset
  openPassage: (id: string, highlight?: string) => void
}

const METRIC_LABELS: Record<string, string> = {
  recall: 'Recall@k',
  mrr: 'MRR',
  chain: 'Whole chain@k',
  recall_twin: 'Recall@k (twin)',
  chain_twin: 'Whole chain@k (twin)',
  answer_correct: 'Correct %',
  answer_partial: 'Answer partial',
  answer_score: 'Mean score (0–10)',
  citation_recall: 'Citation recall',
  citation_precision: 'Citation precision',
  citation_chain: 'Cited whole chain',
  citation_unretrieved: 'Cited unretrieved',
  outcome_incomplete_chain: 'Part of the chain',
  outcome_wrong_company: 'Wrong company',
  outcome_wrong_fiscal_year: 'Right company, other filing',
  outcome_missing_evidence: 'Missing evidence',
  miss_wrong_company: 'Misses: wrong company',
  miss_wrong_fiscal_year: 'Misses: other filing',
  miss_missing_evidence: 'Misses: missing evidence',
  context_wrong_company: 'Context: wrong company',
  context_wrong_filing: 'Context: other filing',
  cited_wrong_company: 'Cited: wrong company',
  cited_wrong_filing: 'Cited: other filing',
}
// The main table shows these; every metric is available in the breakdown.
const HEADLINE = ['answer_correct', 'answer_score', 'recall', 'mrr', 'chain', 'citation_recall', 'citation_precision']
const ERRORS = ['outcome_wrong_company', 'outcome_wrong_fiscal_year', 'outcome_missing_evidence', 'outcome_incomplete_chain']
// Fin-RATE: share of passages in context, and of citations, from the wrong company or another filing of the right one.
const EVIDENCE_ERRORS = ['cited_wrong_company', 'cited_wrong_filing', 'context_wrong_company', 'context_wrong_filing']

function metricLabel(name: string, k?: number) {
  const label = METRIC_LABELS[name] ?? name.replace(/_/g, ' ')
  return k ? label.replace('@k', `@${k}`) : label
}

// Error and miss rates, unretrieved citations, latency and cost: lower is better. Everything else: higher is better.
function lowerIsBetter(metric: string) {
  return /^outcome_wrong_|_wrong_(company|filing)$|missing_evidence|incomplete_chain|miss|citation_unretrieved|latency|cost/.test(
    metric,
  )
}

// The best of `values` for `metric`, respecting its direction; undefined when no arm has a value.
function bestValue(metric: string, values: (number | undefined | null)[]) {
  const known = values.filter((v): v is number => v !== undefined && v !== null && !Number.isNaN(v))
  if (!known.length) return undefined
  return lowerIsBetter(metric) ? Math.min(...known) : Math.max(...known)
}

function fmt(value: number | undefined | null, digits = 3) {
  if (value === undefined || value === null || Number.isNaN(value)) return '—'
  return value.toFixed(digits)
}

function Interval({ ci }: { ci?: [number, number] | null }) {
  if (!ci) return null
  return (
    <span className="ci">
      [{fmt(ci[0])}, {fmt(ci[1])}]
    </span>
  )
}

export function BenchmarksView({ demo, dataset, openPassage }: Props) {
  const [list, setList] = useState<BenchmarkSummary[] | null>(null)
  const [listNotice, setListNotice] = useState<{ placeholder: boolean; notice?: string }>({ placeholder: false })
  const [selected, setSelected] = useState<string | null>(null)
  const [result, setResult] = useState<BenchmarkResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .benchmarks(dataset)
      .then((body) => {
        setList(body.benchmarks)
        setListNotice({ placeholder: body.placeholder, notice: body.notice })
        if (body.benchmarks[0]) setSelected((body.benchmarks.find((b) => demo && !b.retrieval_only) ?? body.benchmarks[0]).name)
      })
      .catch((err: Error) => setError(err.message))
  }, [dataset, demo])

  useEffect(() => {
    if (!selected) return
    let active = true
    api
      .benchmark(dataset, selected)
      .then((body) => {
        if (active) setResult(body.result)
      })
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [dataset, selected])

  return (
    <div className="benchmarks">
      <header className="page-intro">
        <h1>Benchmarks</h1>
        <p>Review retrieval scores and compare saved answers with their supporting passages.</p>
      </header>
      {demo && dataset === 'finmultihopqa' && (
        <p>
          Accuracy uses the balanced 360-question subset. Correct means 10/10. Recorded answer latency includes retrieval and
          varies with machine load.
        </p>
      )}

      <ErrorBox error={error} />
      <Notice placeholder={listNotice.placeholder} notice={listNotice.notice} />
      {list === null && !error && <Spinner />}
      {list && list.length === 0 && (
        <Empty>No aggregate scores saved for this dataset. Explore individual questions below.</Empty>
      )}
      {list && list.length > 0 && (
        <div className="bench-tabs">
          {list.map((b) => (
            <button
              key={b.name}
              className={'tab' + (b.name === selected ? ' active' : '')}
              aria-pressed={b.name === selected}
              onClick={() => {
                if (b.name !== selected) {
                  setResult(null)
                  setError(null)
                  setSelected(b.name)
                }
              }}
            >
              <strong>{b.split}</strong>{' '}
              <span className="muted small">
                {b.name} · {b.questions.toLocaleString()} q
              </span>
            </button>
          ))}
        </div>
      )}
      {selected && !result && !error && <Spinner />}
      {result && <Result result={result} />}

      {(!demo || dataset !== 'finrate') && <QuestionExplorer dataset={dataset} openPassage={openPassage} />}
    </div>
  )
}

function Result({ result }: { result: BenchmarkResult }) {
  const arms = Object.keys(result.arms)
  const metrics = useMemo(() => [...new Set(arms.flatMap((a) => Object.keys(result.arms[a].overall.metrics)))], [arms, result])
  const headline = HEADLINE.filter((m) => metrics.includes(m))
  const errors = ERRORS.filter((m) => metrics.includes(m))
  const evidenceErrors = EVIDENCE_ERRORS.filter((m) => metrics.includes(m))
  const dims = useMemo(() => [...new Set(arms.flatMap((a) => Object.keys(result.arms[a].by ?? {})))], [arms, result])
  const [dim, setDim] = useState<string>('')
  const [metric, setMetric] = useState<string>('')
  const activeDim = dim || dims[0]
  const activeMetric = metric || metrics[0]

  return (
    <>
      <section className="panel">
        <div className="panel-head">
          <h2>{result.population}</h2>
          <span className="muted small">
            {result.questions.toLocaleString()} questions · k = {result.k}
            {result.retrieval_only && ' · retrieval only'}
            {result.judge && ` · judge ${result.judge.model === 'gpt-5.6-luna' ? 'unofficial ' : ''}${result.judge.model}`}
          </span>
        </div>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>System</th>
                <th className="num">{result.retrieval_only ? 'Retrieved' : 'Answered'}</th>
                {headline.map((m) => (
                  <th key={m} className="num">
                    {metricLabel(m, result.k)}
                  </th>
                ))}
                <th className="num">Cost / q</th>
                <th className="num">{result.retrieval_only ? 'Retrieval' : 'Answer'} latency p50 / p95</th>
              </tr>
            </thead>
            <tbody>
              {arms.map((arm) => {
                const r = result.arms[arm]
                const best = (m: string) =>
                  bestValue(
                    m,
                    arms.map((a) => result.arms[a].overall.metrics[m]?.mean),
                  )
                const cost = r.overall.cost?.cost_usd as Stat | undefined
                const latency = r.overall.cost?.latency_ms as Stat | undefined
                return (
                  <tr key={arm}>
                    <th>
                      {armLabel(arm)}
                      <div className="muted small mono">{arm}</div>
                    </th>
                    <td className="num">
                      {r.records.toLocaleString()}
                      {!r.complete && <span className="badge warn">{r.missing} missing</span>}
                    </td>
                    {headline.map((m) => {
                      const s = r.overall.metrics[m]
                      return (
                        <td key={m} className={'num' + (s && s.mean === best(m) && arms.length > 1 ? ' best' : '')}>
                          {m === 'answer_correct' && s
                            ? `${fmt(s.mean * 100, 1)}%`
                            : fmt(s?.mean, m === 'answer_score' ? 2 : 3)}
                          {m === 'answer_correct' && s?.ci95 ? (
                            <span className="ci">[{s.ci95.map((v) => fmt(v * 100, 1) + '%').join(', ')}]</span>
                          ) : (
                            <Interval ci={s?.ci95} />
                          )}
                        </td>
                      )
                    })}
                    <td className="num">{formatUsd(cost?.mean)}</td>
                    <td className="num">
                      {!latency && result.retrieval_only && result.dataset === 'finmultihopqa'
                        ? 'pending'
                        : `${formatMs(latency?.median)} / ${formatMs(latency?.p95)}`}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>

      {errors.length > 0 && (
        <RatePanel
          result={result}
          arms={arms}
          metrics={errors}
          title="Why retrieval missed"
          caption={`share of questions whose top ${result.k} missed gold evidence, by cause`}
        />
      )}

      {evidenceErrors.length > 0 && (
        <RatePanel
          result={result}
          arms={arms}
          metrics={evidenceErrors}
          title="Wrong-company and other-filing evidence"
          caption={`share of citations, and of the top ${result.k} passages, from a company outside the evidence or another filing of the right one; lower is better`}
        />
      )}

      {result.paired.length > 0 && (
        <section className="panel">
          <div className="panel-head">
            <h2>Head to head</h2>
            <span className="muted small">same questions, paired; a tie means p ≥ 0.05</span>
          </div>
          <div className="pairs">
            {result.paired.map((pair) => (
              <div key={pair.a + pair.b} className="pair">
                <h3>
                  {armLabel(pair.a)} <span className="muted">vs</span> {armLabel(pair.b)}
                </h3>
                {Object.entries(pair.overall.metrics)
                  .filter(([m]) => HEADLINE.includes(m))
                  .map(([m, s]) => (
                    <PairRow key={m} name={metricLabel(m, result.k)} stat={s} a={pair.a} b={pair.b} />
                  ))}
              </div>
            ))}
          </div>
        </section>
      )}

      {dims.length > 0 && activeMetric && (
        <section className="panel">
          <div className="panel-head">
            <h2>Breakdown</h2>
            <div className="inline-controls">
              <select value={activeDim} onChange={(e) => setDim(e.target.value)}>
                {dims.map((d) => (
                  <option key={d} value={d}>
                    by {d.replace(/_/g, ' ')}
                  </option>
                ))}
              </select>
              <select value={activeMetric} onChange={(e) => setMetric(e.target.value)}>
                {metrics.map((m) => (
                  <option key={m} value={m}>
                    {metricLabel(m, result.k)}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <Breakdown result={result} arms={arms} dim={activeDim} metric={activeMetric} />
        </section>
      )}
    </>
  )
}

function PairRow({ name, stat, a, b }: { name: string; stat: PairedStat; a: string; b: string }) {
  const total = stat.a_higher + stat.tied + stat.b_higher || 1
  const verdict = stat.verdict === 'tie' ? 'tie' : stat.verdict === 'a_higher' ? '◀ first' : 'second ▶'
  return (
    <div className="pair-row">
      <div className="pair-name">{name}</div>
      <div
        className="pair-bar"
        title={`${stat.a_higher} questions ${a} higher, ${stat.tied} tied, ${stat.b_higher} ${b} higher`}
      >
        <span className="seg a" style={{ flexGrow: stat.a_higher / total }} />
        <span className="seg t" style={{ flexGrow: stat.tied / total }} />
        <span className="seg b" style={{ flexGrow: stat.b_higher / total }} />
      </div>
      <div className="pair-num mono">
        {stat.mean_diff >= 0 ? '+' : ''}
        {fmt(stat.mean_diff)} <Interval ci={stat.bootstrap_ci95 ?? stat.ci95} />
      </div>
      <span
        className={'badge ' + (stat.verdict === 'tie' ? '' : 'ok')}
        title={
          stat.verdict === 'tie'
            ? 'no significant difference'
            : `${stat.verdict === 'a_higher' ? a : b} higher, p = ${stat.p.toFixed(4)}`
        }
      >
        {verdict}
      </span>
    </div>
  )
}

function Breakdown({ result, arms, dim, metric }: { result: BenchmarkResult; arms: string[]; dim: string; metric: string }) {
  const groups = [...new Set(arms.flatMap((a) => Object.keys(result.arms[a].by?.[dim] ?? {})))]
  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr>
            <th>{dim.replace(/_/g, ' ')}</th>
            <th className="num">n</th>
            {arms.map((a) => (
              <th key={a} className="num">
                {armLabel(a)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => {
            const values = arms.map((a) => result.arms[a].by?.[dim]?.[g]?.metrics[metric]?.mean)
            const top = bestValue(metric, values)
            return (
              <tr key={g}>
                <th>{g}</th>
                <td className="num">{result.arms[arms[0]].by?.[dim]?.[g]?.n ?? '—'}</td>
                {values.map((v, i) => (
                  <td key={arms[i]} className={'num' + (v != null && v === top && arms.length > 1 ? ' best' : '')}>
                    <span
                      className="cell-bar"
                      style={{ width: `${Math.max(0, Math.min(1, (v ?? 0) / (metric === 'answer_score' ? 10 : 1))) * 100}%` }}
                    />
                    {fmt(v)}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function QuestionExplorer({ dataset, openPassage }: Props) {
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [pending, setPending] = useState(true)
  const [rows, setRows] = useState<QuestionRow[]>([])
  const [total, setTotal] = useState(0)
  const [hasFile, setHasFile] = useState(true)
  const [chosen, setChosen] = useState<string | null>(null)
  const [compare, setCompare] = useState<{
    question?: string | null
    answers: AnswerRecord[]
    missing: string[]
    placeholder: boolean
    notice?: string
  } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    const timer = setTimeout(() => {
      api
        .questions(dataset, { q: search || undefined, answered: true, limit: 40, offset })
        .then((body) => {
          if (!active) return
          setRows(body.questions)
          setTotal(body.total)
          setHasFile(body.questions_file)
        })
        .catch((err: Error) => {
          if (active) setError(err.message)
        })
        .finally(() => {
          if (active) setPending(false)
        })
    }, 200)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [dataset, search, offset])

  useEffect(() => {
    if (!chosen) return
    let active = true
    api
      .compare(dataset, chosen)
      .then(
        (body) =>
          active &&
          setCompare({
            question: body.question,
            answers: body.answers,
            missing: body.missing_arms,
            placeholder: body.placeholder,
            notice: body.notice,
          }),
      )
      .catch((err: Error) => {
        if (active) setError(err.message)
      })
    return () => {
      active = false
    }
  }, [dataset, chosen])

  function changePage(next: number) {
    setOffset(next)
    setPending(true)
    setError(null)
    setChosen(null)
    setCompare(null)
  }

  // Passages more than one system retrieved, to see where systems agree.
  const shared = useMemo(() => {
    const counts = new Map<string, number>()
    for (const a of compare?.answers ?? [])
      for (const id of a.passage_ids.slice(0, 10)) counts.set(id, (counts.get(id) ?? 0) + 1)
    return counts
  }, [compare])

  if (!pending && !error && !search && !total) return <Empty>No saved answers for this dataset yet.</Empty>

  return (
    <section className="panel explorer">
      <div className="panel-head">
        <h2>Inspect one question</h2>
        <span className="muted small">{total.toLocaleString()} questions with saved answers</span>
      </div>
      <ErrorBox error={error} />
      <div className="explorer-grid">
        <div className="explorer-list">
          <input
            type="search"
            placeholder="Search question text or id"
            value={search}
            aria-label="Search saved answers"
            onChange={(e) => {
              setSearch(e.target.value)
              changePage(0)
            }}
          />
          {!hasFile && (
            <p className="muted small">
              No questions file: run <code>make questions</code> to show question text.
            </p>
          )}
          {pending ? (
            <Spinner />
          ) : (
            <ul key={offset}>
              {rows.map((r) => (
                <li key={r.question_id}>
                  <button
                    className={r.question_id === chosen ? 'active' : ''}
                    onClick={() => {
                      if (chosen !== r.question_id) {
                        setCompare(null)
                        setError(null)
                        setChosen(r.question_id)
                      }
                    }}
                  >
                    <span className="q">{r.question ?? r.question_id}</span>
                    <span className="muted small mono">
                      {r.question_id} · {r.arms.length} system{r.arms.length === 1 ? '' : 's'}
                    </span>
                  </button>
                </li>
              ))}
              {rows.length === 0 && <li className="muted small">No saved answers match.</li>}
            </ul>
          )}
          {total > 40 && (
            <div className="pager">
              <button disabled={pending || !offset} onClick={() => changePage(offset - 40)}>
                Previous
              </button>
              {offset + 1}–{Math.min(offset + 40, total)} of {total}
              <button disabled={pending || offset + 40 >= total} onClick={() => changePage(offset + 40)}>
                Next
              </button>
            </div>
          )}
        </div>
        <div className="explorer-detail">
          {!chosen && <Empty>Pick a question to see every system's answer, evidence and path side by side.</Empty>}
          {chosen && !compare && !error && <Spinner />}
          {compare && (
            <>
              <Notice placeholder={compare.placeholder} notice={compare.notice} />
              {compare.question && <p className="explorer-question">{compare.question}</p>}
              <div className="compare-cols">
                {compare.answers.map((a) => (
                  <article key={a.arm} className="compare-card">
                    <header>
                      <strong>{armLabel(a.arm)}</strong>
                      <span className="muted small">
                        {formatUsd(a.cost_usd)} · {formatMs(a.latency_ms)}
                      </span>
                    </header>
                    <p className="answer-text small-answer">{a.answer || <span className="muted">No answer.</span>}</p>
                    <ol className="evidence-list compact">
                      {a.passage_ids.slice(0, 10).map((id, i) => (
                        <li key={id} className={a.citations.includes(id) ? 'cited' : ''}>
                          <span className="rank">{i + 1}</span>
                          <button className="link" onClick={() => openPassage(id, compare.question ?? undefined)}>
                            {shortPassage(id)}
                          </button>
                          {(shared.get(id) ?? 0) > 1 && <span className="dot" title="also retrieved by another system" />}
                        </li>
                      ))}
                    </ol>
                    {a.graph_paths.some((p) => p.length) && (
                      <details>
                        <summary>{a.graph_paths.filter((p) => p.length).length} graph paths</summary>
                        <GraphPaths
                          paths={a.graph_paths}
                          onOpenPassage={(id) => openPassage(id, compare.question ?? undefined)}
                        />
                      </details>
                    )}
                  </article>
                ))}
              </div>
              {compare.missing.length > 0 && <p className="muted small">No saved answer from: {compare.missing.join(', ')}</p>}
            </>
          )}
        </div>
      </div>
    </section>
  )
}

function RatePanel({
  result,
  arms,
  metrics,
  title,
  caption,
}: {
  result: BenchmarkResult
  arms: string[]
  metrics: string[]
  title: string
  caption: string
}) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>{title}</h2>
        <span className="muted small">{caption}</span>
      </div>
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th>System</th>
              {metrics.map((m) => (
                <th key={m} className="num">
                  {metricLabel(m)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {arms.map((arm) => (
              <tr key={arm}>
                <th>{armLabel(arm)}</th>
                {metrics.map((m) => {
                  const v = result.arms[arm].overall.metrics[m]?.mean
                  const best = bestValue(
                    m,
                    arms.map((a) => result.arms[a].overall.metrics[m]?.mean),
                  )
                  return (
                    <td key={m} className={'num' + (v !== undefined && v === best && arms.length > 1 ? ' best' : '')}>
                      <span className="cell-bar err" style={{ width: `${Math.min(1, v ?? 0) * 100}%` }} />
                      {v === undefined ? '—' : `${(v * 100).toFixed(1)}%`}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
