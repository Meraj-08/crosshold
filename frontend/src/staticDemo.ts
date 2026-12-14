import snapshot from './demo.json' with { type: 'json' }
import type { AnswerRecord, BenchmarkResult, Dataset, Passage, api } from './api'

const answers = new Map<string, AnswerRecord>(Object.entries(snapshot.answers.curated as Record<string, AnswerRecord>))
const passages = new Map<string, Passage>(Object.entries(snapshot.passages as Record<string, Passage>))
const questions = Object.entries(snapshot.questions).map(([question_id, question]) => ({
  question_id, question, arms: ['curated'],
}))
const scores = (dataset: Dataset) => Object.entries(dataset === 'finrate' ? snapshot.finrate : snapshot.scores)
  .map(([name, result]) => ({ name, ...result } as BenchmarkResult & { name: string }))

function envelope(dataset: Dataset) {
  return { dataset, placeholder: false }
}

function curated(dataset: Dataset, question: string, arm = 'curated') {
  const row = questions.find(q => q.question.toLowerCase() === question.trim().toLowerCase())
  const answer = row && answers.get(row.question_id)
  if (!answer || dataset !== 'finmultihopqa' || !['hybrid', 'curated'].includes(arm)) {
    throw new Error('Read-only demo. Choose one of the saved questions on the Ask tab.')
  }
  return answer
}

export const staticDemo: typeof api = {
  async health() {
    return { status: 'ok', engine: { name: 'demo', placeholder: false }, datasets: {
      finmultihopqa: { corpus_passages: passages.size, questions: questions.length,
        benchmarks: scores('finmultihopqa').length, arms_with_answers: ['curated'] },
      finrate: { corpus_passages: 0, questions: 0, benchmarks: scores('finrate').length, arms_with_answers: [] },
    } }
  },
  async companies(dataset) {
    return { ...envelope(dataset), corpus_available: true, companies: snapshot.companies }
  },
  async benchmarks(dataset) {
    return { ...envelope(dataset), benchmarks: scores(dataset) }
  },
  async benchmark(dataset, name) {
    const result = scores(dataset).find(row => row.name === name)
    if (!result) throw new Error('Unknown benchmark')
    return { ...envelope(dataset), name, result }
  },
  async questions(dataset, { q, offset = 0, limit = 100 } = {}) {
    const rows = questions.filter(row => dataset === 'finmultihopqa' &&
      row.question.toLowerCase().includes(q?.toLowerCase() ?? ''))
    return { ...envelope(dataset), questions_file: true, total: rows.length, offset,
      questions: rows.slice(offset, offset + limit), arms: ['curated'] }
  },
  async compare(dataset, question_id, arms = ['curated']) {
    const answer = answers.get(question_id)
    if (!answer || dataset !== answer.dataset) throw new Error('Choose a saved question.')
    return { ...envelope(dataset), question_id, question: questions.find(q => q.question_id === question_id)?.question,
      answers: arms.includes('curated') ? [answer] : [], missing_arms: arms.filter(a => a !== 'curated') }
  },
  async ask({ dataset, question, arm }) {
    return { ...envelope(dataset), answer: curated(dataset, question, arm) }
  },
  async graph(dataset, question) {
    const { passage_ids, graph_paths } = curated(dataset, question)
    return { ...envelope(dataset), question, retrieval: { passage_ids, graph_paths,
      passages: passage_ids.map(id => passages.get(id)!.text), retrieval_ms: 0, tokens: 0 } }
  },
  async evidence(dataset, id) {
    const passage = passages.get(id)
    if (!passage || passage.dataset !== dataset) throw new Error('Unknown filing')
    return { ...envelope(dataset), passage, filing_reference: snapshot.references[id as keyof typeof snapshot.references] }
  },
  async history(dataset, company, topic = '', as_of = '') {
    const periods = [...passages.values()]
      .filter(p => p.dataset === dataset && p.company === company && p.text.toLowerCase().includes(topic.toLowerCase()))
      .map(p => ({ fiscal_year: p.fiscal_year!, filing_type: p.filing_type, filing_date: p.filing_date,
        public_as_of: p.filing_date && as_of ? p.filing_date <= as_of : null,
        disclosures: [{ passage_id: p.passage_id, summary: p.text }] }))
      .sort((a, b) => a.fiscal_year - b.fiscal_year)
    return { ...envelope(dataset), company, topic: topic || null, as_of: as_of || null, periods }
  },
}
