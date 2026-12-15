import { useEffect, useState } from 'react'
import { answerLabel, askLive, endpoint, type LiveAnswer } from '../liveApi'

export function LiveAsk() {
  const [api, setApi] = useState<string | null>()
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<LiveAnswer>()
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let active = true
    endpoint().catch(() => null).then(value => { if (active) setApi(value) })
    return () => { active = false }
  }, [])
  if (api === undefined) return null
  if (!api) return (
    <p role="status">
      <strong>Recorded demo.</strong> Live answers are unavailable. Recorded mode shows only saved examples
      and computes no new answers. For other questions, try again when the live service is available or{' '}
      <a href="https://github.com/Meraj-08/crosshold/blob/1eaed0984b673731db3adaf5aba0ec87f054d5f1/frontend/README.md#run">
        run Crosshold locally
      </a> with generation enabled.
    </p>
  )
  return (
    <section aria-label="Live research">
      <form className="ask-box" onSubmit={async event => {
        event.preventDefault()
        if (busy || !question.trim()) return
        setBusy(true)
        setResult(undefined)
        try { setResult(await askLive(api, question.trim())) }
        catch { setApi(null) }
        finally { setBusy(false) }
      }}>
        <p className="small">The live service may reuse a cached answer.</p>
        <div className="entry">
          <textarea rows={3} maxLength={500} required aria-label="Live question" readOnly={busy}
            placeholder="Ask about the companies in these filings…" value={question}
            onChange={event => setQuestion(event.target.value)} />
        </div>
        <button className="primary ask-btn" disabled={busy || !question.trim()}>
          {busy ? 'Checking filings…' : 'Ask live'}
        </button>
      </form>
      {result && <article aria-live="polite">
        <strong>{answerLabel(result.cached)}</strong>
        <h3>{result.answer}</h3>
        <p>{result.explanation}</p>
        {result.evidence.map(e => <p key={e.passage_id}><strong>{e.passage_id}</strong> {e.snippet}</p>)}
        <small>{result.licence}</small>
      </article>}
    </section>
  )
}
