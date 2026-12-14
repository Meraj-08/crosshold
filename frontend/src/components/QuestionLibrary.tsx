import { useEffect, useRef, useState } from 'react'
import { ArrowUpLeft, ChevronLeft, ChevronRight, Search, X } from 'lucide-react'
import { api, COMPANY_NAMES, type Dataset, type QuestionRow } from '../api'
import { ErrorBox, Spinner } from './common'

const PAGE = 12

export function QuestionLibrary({
  dataset,
  tickers,
  close,
  onPick,
}: {
  dataset: Dataset
  tickers: string[]
  close: () => void
  onPick: (question: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<{ questions: QuestionRow[]; total: number }>()
  const [error, setError] = useState('')

  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])

  useEffect(() => {
    let active = true
    const timer = setTimeout(() => {
      api
        .questions(dataset, { q: search.trim(), limit: PAGE, offset })
        .then((body) => {
          if (active) setData(body)
        })
        .catch((err) => {
          if (active) setError(err.message)
        })
    }, 180)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [dataset, search, offset])

  function changePage(next: number) {
    setData(undefined)
    setError('')
    setOffset(next)
  }

  return (
    <dialog
      className="library"
      ref={dialog}
      aria-label="Question library"
      onCancel={close}
      onClick={(e) => {
        if (e.target === dialog.current) close()
      }}
    >
      <section>
        <div className="panel-head">
          <h2>Question library</h2>
          <button className="icon-btn" onClick={close} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <label>
          <Search size={17} />
          <input
            type="search"
            autoFocus
            placeholder="Search by company or topic"
            aria-label="Search questions"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              changePage(0)
            }}
          />
        </label>
        {tickers.length > 0 && (
          <div className="library-companies" role="group" aria-label="Search by watchlist company">
            {tickers.map((ticker) => {
              const name = COMPANY_NAMES[ticker] ?? ticker
              const active = name === search
              return (
                <button
                  key={ticker}
                  aria-pressed={active}
                  title={name}
                  onClick={() => {
                    setSearch(active ? '' : name)
                    changePage(0)
                  }}
                >
                  {ticker}
                </button>
              )
            })}
          </div>
        )}
        <div className="library-list" key={offset + search}>
          <ErrorBox error={error} />
          {!error && !data && <Spinner />}
          {data && !data.questions.some((q) => q.question) && (
            <p className="muted">No questions found. Try another company or topic.</p>
          )}
          {data?.questions.map(
            (row) =>
              row.question && (
                <button
                  key={row.question_id}
                  onClick={() => {
                    close()
                    onPick(row.question!)
                  }}
                >
                  {row.question}
                  <ArrowUpLeft size={17} />
                </button>
              ),
          )}
        </div>
        {data && data.total > 0 && (
          <footer>
            {offset + 1}–{offset + data.questions.length} of {data.total.toLocaleString()}
            <button
              className="icon-btn"
              disabled={!offset}
              aria-label="Previous questions"
              onClick={() => changePage(offset - PAGE)}
            >
              <ChevronLeft size={18} />
            </button>
            <button
              className="icon-btn"
              disabled={offset + PAGE >= data.total}
              aria-label="Next questions"
              onClick={() => changePage(offset + PAGE)}
            >
              <ChevronRight size={18} />
            </button>
          </footer>
        )}
      </section>
    </dialog>
  )
}
