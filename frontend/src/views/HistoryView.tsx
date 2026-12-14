import { useEffect, useState } from 'react'
import { ArrowRight, Building2, CalendarDays, Search } from 'lucide-react'
import { api, COMPANY_NAMES, shortPassage, type Company, type Dataset, type Period } from '../api'
import { CompanyMark } from '../components/CompanyMark'
import { Empty, ErrorBox, Highlight, Mark, Notice, PageHead, Spinner } from '../components/common'

const TOPICS = {
  finmultihopqa: ['segments', 'joint venture', 'debt', 'acquisition', 'dividends'],
  finrate: ['repurchases', 'inventory', 'risk', 'dividends', 'acquisition'],
}

interface Props {
  demo?: boolean
  dataset: Dataset
  openPassage: (id: string, highlight?: string) => void
}

/** One company's disclosures by fiscal period, and what was public on a chosen date. */
export function HistoryView({ demo, dataset, openPassage }: Props) {
  const [companies, setCompanies] = useState<Company[]>([])
  const [company, setCompany] = useState(dataset === 'finrate' ? 'VLO' : 'DIS')
  const [topic, setTopic] = useState(dataset === 'finrate' ? 'repurchases' : 'segments')
  const [asOf, setAsOf] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [data, setData] = useState<{
    periods: Period[]
    placeholder: boolean
    notice?: string
    topic: string
    asOf: string
  } | null>(null)

  const [request, setRequest] = useState({ company, topic, asOf })

  function submit(next = company, nextTopic = topic) {
    setBusy(true)
    setData(null)
    setError(null)
    setCompany(next)
    setTopic(nextTopic)
    setRequest({ company: next, topic: nextTopic.trim(), asOf })
  }

  useEffect(() => {
    api
      .companies(dataset)
      .then((body) => {
        setCompanies(body.companies)
        if (!body.companies.length) {
          setError('No companies available for this dataset.')
          setBusy(false)
        }
        if (!body.companies.some((c) => c.company === company) && body.companies[0]) submit(body.companies[0].company)
      })
      .catch((err: Error) => {
        setBusy(false)
        setError(err.message)
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataset])

  // With a topic, filings that never mention it carry no disclosures: list them in one line, not as empty cards.
  const periods = data?.periods ?? []
  const loadedTopic = data?.topic ?? ''
  const shown = loadedTopic ? periods.filter((p) => p.disclosures.length > 0) : periods
  const quiet = loadedTopic ? periods.filter((p) => p.disclosures.length === 0) : []
  const quietDates = quiet.map((p) => p.filing_date ?? (p.fiscal_year != null ? `FY${p.fiscal_year}` : null)).filter(Boolean)
  const quietRange = quietDates.length ? `${quietDates[0]} – ${quietDates[quietDates.length - 1]}` : ''

  useEffect(() => {
    if (!companies.length) return
    let active = true
    const { company, topic, asOf } = request
    api
      .history(dataset, company, topic || undefined, asOf || undefined)
      .then((body) => {
        if (active) setData({ periods: body.periods, placeholder: body.placeholder, notice: body.notice, topic, asOf })
      })
      .catch((err) => {
        if (active) setError(err.message)
      })
      .finally(() => {
        if (active) setBusy(false)
      })
    return () => {
      active = false
    }
  }, [companies, dataset, request])

  const shownCompany = data ? request.company : company
  return (
    <div className="history">
      <PageHead
        eyebrow="Filing history"
        title={
          <>
            See how a disclosure <Mark>changed</Mark>, year by year.
          </>
        }
        lede="Pick a company and a topic. Each filing that mentions it lines up on the timeline, and every excerpt opens the full passage."
      />
      <form
        className="panel history-controls"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <label className="field company-field">
          <span className="field-label">Company</span>
          <span className="field-box">
            <CompanyMark ticker={company} />
            <select value={company} onChange={(e) => submit(e.target.value)}>
              {companies.map((c) => (
                <option key={c.company} value={c.company}>
                  {COMPANY_NAMES[c.company] ?? c.company} ({c.company})
                </option>
              ))}
            </select>
          </span>
        </label>
        <label className="field topic-field">
          <span className="field-label">Topic</span>
          <span className="field-box">
            <Search size={16} />
            <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="segments, debt, joint ventures…" />
          </span>
        </label>
        {(demo || dataset === 'finrate') && (
          <label className="field date-field">
            <span className="field-label">Public as of</span>
            <span className="field-box">
              <CalendarDays size={16} />
              <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
            </span>
          </label>
        )}
        <button className="primary" type="submit" disabled={busy || !companies.length}>
          {busy ? <Spinner label="Comparing" /> : (
            <>
              Compare periods <ArrowRight size={17} />
            </>
          )}
        </button>
        {!demo && (
          <div className="topic-chips" role="group" aria-label="Suggested topics">
            <span className="muted small">Try</span>
            {TOPICS[dataset].map((t) => (
              <button
                key={t}
                type="button"
                aria-pressed={request.topic === t}
                disabled={busy || !companies.length}
                onClick={() => submit(company, t)}
              >
                {t}
              </button>
            ))}
          </div>
        )}
      </form>

      <ErrorBox error={error} />
      {data && <Notice placeholder={data.placeholder} notice={data.notice} />}

      {busy && !data && !error && (
        <div className="timeline-skeleton" aria-hidden>
          {[0, 1, 2].map((i) => (
            <span key={i} style={{ animationDelay: i * 120 + 'ms' }} />
          ))}
        </div>
      )}

      {data && (
        <div className="history-head">
          <span className="history-mark">
            {shownCompany ? <CompanyMark ticker={shownCompany} /> : <Building2 size={18} />}
          </span>
          <div>
            <h2>{COMPANY_NAMES[shownCompany] ?? shownCompany}</h2>
            <p className="muted small">
              {shown.length} filing{shown.length === 1 ? '' : 's'} on{' '}
              {loadedTopic ? <b className="topic-tag">{loadedTopic}</b> : 'every topic'}
              {data.asOf && <> · public status on {data.asOf}</>}
            </p>
          </div>
        </div>
      )}
      {data && shown.length === 0 && <Empty>No disclosures for this company and topic.</Empty>}

      {data && quiet.length > 0 && (
        <p className="muted small quiet">
          {quiet.length} of {data.periods.length} filings never mention “{loadedTopic}” and are hidden
          {quietRange && ` (${quietRange})`}.
        </p>
      )}

      {data && shown.length > 0 && (
        <ol className="timeline">
          {shown.map((p, i) => (
            <li
              key={`${p.fiscal_year}-${p.filing_date}-${p.filing_type}`}
              className={'period' + (p.public_as_of === false ? ' future' : '')}
              style={{ animationDelay: Math.min(i, 8) * 70 + 'ms' }}
            >
              <div className="period-node" aria-hidden>
                <span />
              </div>
              <div className="period-card">
                <header>
                  <div className="period-year">{p.fiscal_year != null ? `FY${p.fiscal_year}` : (p.filing_date ?? 'Undated')}</div>
                  <div className="period-meta">
                    {p.filing_type ?? 'filing'}
                    {p.fiscal_year != null && p.filing_date && ` · filed ${p.filing_date}`}
                  </div>
                  {p.public_as_of === true && <span className="badge ok">public on {data.asOf}</span>}
                  {p.public_as_of === false && <span className="badge warn">not yet public on {data.asOf}</span>}
                </header>
                <ul>
                  {p.disclosures.map((d) => (
                    <li key={d.passage_id}>
                      <button className="disclosure" onClick={() => openPassage(d.passage_id, loadedTopic)}>
                        <span className="disclosure-ref">{shortPassage(d.passage_id)}</span>
                        <span className="disclosure-text">
                          <Highlight text={d.summary} terms={loadedTopic} />
                        </span>
                        <span className="disclosure-open">
                          Read passage <ArrowRight size={14} />
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ol>
      )}
      <p className="muted small footnote">
        {demo
          ? 'Saved demo entries summarize filings. Public status is unknown when filing dates are unavailable.'
          : dataset === 'finrate'
            ? 'The public date filter uses the SEC filing date. Later filings are marked separately.'
            : 'Years come from filing names and may differ from fiscal periods. This dataset omits filing dates.'}
      </p>
    </div>
  )
}
