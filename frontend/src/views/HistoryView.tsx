import { useEffect, useState } from 'react'
import { api, COMPANY_NAMES, shortPassage, type Company, type Dataset, type Period } from '../api'
import { Empty, ErrorBox, Highlight, Notice, Spinner } from '../components/common'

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

  function submit(next = company) {
    setBusy(true)
    setData(null)
    setError(null)
    setCompany(next)
    setRequest({ company: next, topic: topic.trim(), asOf })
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

  return (
    <div className="history">
      <header className="page-intro">
        <h1>Filing history</h1>
        <p>Compare disclosures over time. Open any excerpt to read the full passage.</p>
      </header>
      <form
        className="panel history-controls"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <label>
          Company
          <select value={company} onChange={(e) => submit(e.target.value)}>
            {companies.map((c) => (
              <option key={c.company} value={c.company}>
                {COMPANY_NAMES[c.company] ?? c.company} ({c.company})
              </option>
            ))}
          </select>
        </label>
        <label>
          Topic
          <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="segments, debt, joint ventures…" />
        </label>
        {(demo || dataset === 'finrate') && (
          <label>
            Public as of
            <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
          </label>
        )}
        <button className="primary" type="submit" disabled={busy || !companies.length}>
          {busy ? <Spinner label="Comparing" /> : 'Compare periods'}
        </button>
      </form>

      <ErrorBox error={error} />
      {data && <Notice placeholder={data.placeholder} notice={data.notice} />}

      {data && (
        <h2 className="history-title">
          {COMPANY_NAMES[company] ?? company} · {loadedTopic || 'All topics'}
        </h2>
      )}
      {data && shown.length === 0 && <Empty>No disclosures for this company and topic.</Empty>}

      {data && quiet.length > 0 && (
        <p className="muted small quiet">
          {quiet.length} of {data.periods.length} filings never mention “{loadedTopic}” and are hidden
          {quietRange && ` (${quietRange})`}.
        </p>
      )}

      {data && shown.length > 0 && (
        <div className="timeline">
          {shown.map((p) => (
            <section
              key={`${p.fiscal_year}-${p.filing_date}-${p.filing_type}`}
              className={'period' + (p.public_as_of === false ? ' future' : '')}
            >
              <header>
                <div className="period-year">{p.fiscal_year != null ? `FY${p.fiscal_year}` : (p.filing_date ?? 'Undated')}</div>
                <div className="muted small">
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
                      <span className="small muted">{shortPassage(d.passage_id)}</span>
                      <span>
                        <Highlight text={d.summary} terms={loadedTopic} />
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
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
