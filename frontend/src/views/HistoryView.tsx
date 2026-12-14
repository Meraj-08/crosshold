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
  const [company, setCompany] = useState('DIS')
  const [topic, setTopic] = useState('segments')
  const [asOf, setAsOf] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [data, setData] = useState<{ periods: Period[]; placeholder: boolean; notice?: string; topic: string } | null>(null)

  useEffect(() => {
    api
      .companies(dataset)
      .then((body) => {
        setCompanies(body.companies)
        if (!body.companies.some((c) => c.company === company) && body.companies[0]) setCompany(body.companies[0].company)
      })
      .catch((err: Error) => setError(err.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataset])

  // With a topic, filings that never mention it carry no disclosures: list them in one line, not as empty cards.
  const periods = data?.periods ?? []
  const loadedTopic = data?.topic ?? ''
  const shown = loadedTopic ? periods.filter((p) => p.disclosures.length > 0) : periods
  const quiet = loadedTopic ? periods.filter((p) => p.disclosures.length === 0) : []
  const quietDates = quiet.map((p) => p.filing_date ?? (p.fiscal_year != null ? `FY${p.fiscal_year}` : null)).filter(Boolean)
  const quietRange = quietDates.length ? `${quietDates[0]} – ${quietDates[quietDates.length - 1]}` : ''

  async function load() {
    setBusy(true)
    setError(null)
    try {
      const body = await api.history(dataset, company, topic || undefined, asOf || undefined)
      setData({ periods: body.periods, placeholder: body.placeholder, notice: body.notice, topic })
    } catch (err) {
      setError((err as Error).message)
      setData(null)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (companies.length) load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companies, company])

  return (
    <div className="history">
      <form
        className="panel history-controls"
        onSubmit={(e) => {
          e.preventDefault()
          load()
        }}
      >
        <label>
          Company
          <select value={company} onChange={(e) => setCompany(e.target.value)}>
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
        <label>
          Public as of
          <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </label>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? <Spinner /> : 'Compare periods'}
        </button>
      </form>

      <ErrorBox error={error} />
      {data && <Notice placeholder={data.placeholder} notice={data.notice} />}

      {data && shown.length === 0 && <Empty>No disclosures for this company and topic.</Empty>}

      {data && quiet.length > 0 && (
        <p className="muted small">
          {quiet.length} of {data.periods.length} filings never mention “{loadedTopic}” and are hidden
          {quietRange && ` (${quietRange})`}.
        </p>
      )}

      {data && shown.length > 0 && (
        <div className="timeline">
          {shown.map((p) => (
            <section key={`${p.fiscal_year}-${p.filing_date}-${p.filing_type}`} className={'period' + (p.public_as_of === false ? ' future' : '')}>
              <header>
                <div className="period-year">{p.fiscal_year != null ? `FY${p.fiscal_year}` : p.filing_date ?? 'Undated'}</div>
                <div className="muted small">
                  {p.filing_type ?? 'filing'}
                  {p.fiscal_year != null && ` · filed ${p.filing_date ?? 'date unknown'}`}
                </div>
                {p.public_as_of === true && <span className="badge ok">public on {asOf}</span>}
                {p.public_as_of === false && <span className="badge warn">not yet public on {asOf}</span>}
              </header>
              <ul>
                {p.disclosures.map((d) => (
                  <li key={d.passage_id}>
                    <button className="disclosure" onClick={() => openPassage(d.passage_id, topic)}>
                      <span className="small muted">{shortPassage(d.passage_id)}</span>
                      <span>
                        <Highlight text={d.summary} terms={topic} />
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
        {demo ? <>
        Open a disclosure for evidence. Saved demo entries summarize filings.
        Public status is unknown where filing dates are unavailable.
        </> : <>
        Each line is the passage's sentence that best matches the topic, quoted verbatim; open it for the full passage.
        {dataset === 'finrate'
          ? ' Fin-RATE filings carry their SEC filing date, so "public as of" marks which were public on the chosen date.'
          : ' FinMultiHopQA labels each filing by the year in its file name, which is not the fiscal period for every filing, and gives no filing dates, so "public as of" needs a dataset that has them.'}
        </>}
      </p>
    </div>
  )
}
