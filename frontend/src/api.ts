import { staticDemo } from './staticDemo'
// Typed client for the Crosshold API (backend/README.md). Every response carries `dataset` and `placeholder`.

let apiBase = (import.meta.env.VITE_API_BASE ?? '/api').replace(/\/+$/, '')

export type Dataset = 'finmultihopqa' | 'finrate'
export const DATASETS: { id: Dataset; label: string }[] = [
  { id: 'finmultihopqa', label: 'FinMultiHopQA' },
  { id: 'finrate', label: 'Fin-RATE' },
]

export const ARMS = ['hybrid', 'hybrid_no_walk', 'selfgraph_stock', 'vector_filtered', 'vector'] as const
export type Arm = (typeof ARMS)[number]
export const ARM_LABELS: Record<string, string> = {
  curated: 'Curated answer',
  hybrid: 'Crosshold hybrid',
  hybrid_no_walk: 'Hybrid, no walk',
  selfgraph_stock: 'SelfGraph stock',
  vector_filtered: 'Filtered vector',
  vector: 'Dense vector',
}
export const ARM_HINTS: Record<string, string> = {
  hybrid: 'Entities in the question, a walk through the filing graph, fused with vector search',
  hybrid_no_walk: 'The hybrid with the graph walk switched off: same facts, no traversal',
  selfgraph_stock: 'SelfGraph retrieval as shipped, on the same graph',
  vector_filtered: 'Dense + keyword search, filtered to the companies and years named, reranked',
  vector: 'Dense vector search over every passage: the required baseline',
}

/** A readable name for any saved arm, including offline stand-in runs. */
export function armLabel(name: string): string {
  if (ARM_LABELS[name]) return ARM_LABELS[name]
  const model = name.match(/^standin_model_(.+)$/)
  if (model && ARM_LABELS[model[1]]) return `${ARM_LABELS[model[1]]} · stand-in answers`
  const run = name.match(/^standin_ret_(.+)$/)
  if (run && ARM_LABELS[run[1]]) return `${ARM_LABELS[run[1]]} · stand-in answers`
  // standin_<arm> runs keyword (BM25) retrieval in that arm's slot, with stand-in answers.
  if (name === 'standin_vector') return 'Keyword BM25 · stand-in answers'
  if (name === 'standin_vector_filtered') return 'Keyword BM25, filtered · stand-in answers'
  const lexical = name.match(/^standin_(.+)$/)
  if (lexical && ARM_LABELS[lexical[1]]) return `${ARM_LABELS[lexical[1]]} · keyword stand-in`
  return name
}

export const COMPANY_NAMES: Record<string, string> = {
  COP: 'ConocoPhillips',
  CVX: 'Chevron',
  DIS: 'Disney',
  DUK: 'Duke Energy',
  GM: 'General Motors',
  NEE: 'NextEra Energy',
  SO: 'Southern Company',
  XOM: 'ExxonMobil',
  FIGS: 'FIGS',
  PSX: 'Phillips 66',
  RL: 'Ralph Lauren',
  VFC: 'VF Corporation',
  VLO: 'Valero Energy',
}

const TICKER_BY_NAME: Record<string, string> = Object.fromEntries(
  Object.entries(COMPANY_NAMES).map(([ticker, name]) => [name.toLowerCase(), ticker]),
)

/** The ticker if a graph node is one of our companies (by ticker or by name), else null. */
export function companyOf(node: string): string | null {
  if (node in COMPANY_NAMES) return node
  const low = node.toLowerCase()
  return TICKER_BY_NAME[low] ?? Object.entries(TICKER_BY_NAME).find(([name]) => low.startsWith(name))?.[1] ?? null
}

export interface Envelope {
  dataset: Dataset
  placeholder: boolean
  notice?: string
}

export interface Hop {
  from: string
  relation: string
  to: string
  passage_id: string
}
export type GraphPath = Hop[]

export interface AnswerRecord {
  question_id: string | null
  dataset: Dataset
  arm: string
  answer: string
  explanation: string
  citations: string[]
  passage_ids: string[]
  graph_paths: GraphPath[]
  cost_usd: number
  latency_ms: number
  input_tokens: number
  output_tokens: number
  model?: string
  transport?: string
}

export interface Retrieval {
  passage_ids: string[]
  passages: string[]
  graph_paths: GraphPath[]
  retrieval_ms: number
  tokens: number
}

export interface Filing {
  fiscal_year: number | null
  filing_type: string | null
  filing_date: string | null
  passages: number
}
export interface Company {
  company: string
  fiscal_years: (number | null)[]
  passages: number | null
  filings: Filing[]
}

export interface Passage {
  passage_id: string
  dataset: Dataset
  company: string
  fiscal_year: number | null
  filing_type: string | null
  filing_date: string | null
  section: string | null
  text: string
  source_url: string | null
}
export interface FilingReference {
  company: string
  fiscal_year: number | null
  filing_type: string | null
  filing_date: string | null
  section: string | null
  source_url: string | null
  source_file: string | null
  page: string | null
  chunk: string | null
}

export interface Period {
  fiscal_year: number | null
  filing_type: string | null
  filing_date: string | null
  public_as_of: boolean | null
  disclosures: { passage_id: string; summary: string }[]
}

export interface Stat {
  mean: number
  ci95?: [number, number] | null
  total?: number
  median?: number
  p95?: number
  mean_with_build?: number
}
export interface Summary {
  n: number
  metrics: Record<string, Stat>
  cost?: Record<string, Stat | number>
}
export interface ArmResult {
  records: number
  missing: number
  complete: boolean
  overall: Summary
  by?: Record<string, Record<string, Summary>>
  failures?: Record<string, unknown>
}
export interface PairedStat {
  mean_diff: number
  ci95: [number, number] | null
  p: number
  a_higher: number
  tied: number
  b_higher: number
  verdict: 'tie' | 'a_higher' | 'b_higher'
  bootstrap_ci95?: [number, number] | null
}
export interface PairedGroup {
  n: number
  metrics: Record<string, PairedStat>
  cost?: Record<string, PairedStat | number>
}
export interface PairedResult extends PairedGroup {
  a: string
  b: string
  overall: PairedGroup
  by?: Record<string, Record<string, PairedGroup>>
}
export interface BenchmarkSummary {
  name: string
  split: string
  population: string
  questions: number
  k: number
  retrieval_only: boolean
  arms: Record<string, { records: number; missing: number; complete: boolean; overall: Summary }>
}
export interface BenchmarkResult {
  dataset: Dataset
  split: string
  population: string
  questions: number
  k: number
  retrieval_only: boolean
  arms: Record<string, ArmResult>
  paired: PairedResult[]
  judge?: { model: string }
}

export interface Health {
  status: string
  engine: {
    name: string
    placeholder: boolean
    model?: string
    retrieve?: string
    mode?: string
    arms?: string[]
    placeholder_routes?: string[]
  }
  datasets: Record<
    string,
    { corpus_passages: number | null; questions: number | null; benchmarks: number; arms_with_answers: string[] }
  >
}

export interface QuestionRow {
  question_id: string
  question: string | null
  arms: string[]
}

export class ApiError extends Error {
  code: string
  status: number
  constructor(status: number, code: string, message: string) {
    super(message)
    this.code = code
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(apiBase + path, init)
    // A Vite server started without the project's proxy serves index.html for unknown GETs.
    // Only use the local development API for that case. Never replay a POST.
    if (
      import.meta.env.DEV &&
      !import.meta.env.VITE_API_BASE &&
      !init?.method &&
      ['localhost', '127.0.0.1'].includes(location.hostname) &&
      response.headers.get('content-type')?.includes('text/html')
    ) {
      apiBase = 'http://127.0.0.1:8000'
      response = await fetch(apiBase + path)
    }
  } catch {
    throw new ApiError(0, 'unreachable', 'The API is not reachable. Start it with `make serve` from the repository root.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const err = body?.error
    throw new ApiError(response.status, err?.code ?? 'http_error', err?.message ?? `HTTP ${response.status}`)
  }
  if (!body) throw new ApiError(502, 'invalid_response', 'Invalid API response. Check the connection and try again.')
  return body as T
}

function query(params: Record<string, string | number | boolean | undefined | null | string[]>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) value.forEach((v) => search.append(key, v))
    else search.append(key, String(value))
  }
  return search.toString()
}

const backendApi = {
  health: () => request<Health>('/health'),
  companies: (dataset: Dataset) =>
    request<Envelope & { corpus_available: boolean; companies: Company[] }>(`/companies?${query({ dataset })}`),
  evidence: (dataset: Dataset, passage_id: string) =>
    request<Envelope & { passage: Passage; filing_reference: FilingReference }>(`/evidence?${query({ dataset, passage_id })}`),
  ask: (body: { dataset: Dataset; question: string; arm: string; top_k: number; token_budget: number }) =>
    request<Envelope & { answer: AnswerRecord }>('/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  graph: (dataset: Dataset, question: string, top_k: number, token_budget: number) =>
    request<Envelope & { question: string; retrieval: Retrieval }>(
      `/graph?${query({ dataset, question, top_k, token_budget })}`,
    ),
  history: (dataset: Dataset, company: string, topic?: string, as_of?: string) =>
    request<Envelope & { company: string; topic: string | null; as_of: string | null; periods: Period[] }>(
      `/history?${query({ dataset, company, topic, as_of })}`,
    ),
  benchmarks: (dataset: Dataset) => request<Envelope & { benchmarks: BenchmarkSummary[] }>(`/benchmarks?${query({ dataset })}`),
  benchmark: (dataset: Dataset, name: string) =>
    request<Envelope & { name: string; result: BenchmarkResult }>(`/benchmarks?${query({ dataset, name })}`),
  questions: (dataset: Dataset, opts: { q?: string; answered?: boolean; limit?: number; offset?: number } = {}) =>
    request<Envelope & { questions_file: boolean; total: number; offset: number; questions: QuestionRow[]; arms: string[] }>(
      `/questions?${query({ dataset, ...opts })}`,
    ),
  compare: (dataset: Dataset, question_id: string, arms?: string[]) =>
    request<Envelope & { question_id: string; question?: string | null; answers: AnswerRecord[]; missing_arms: string[] }>(
      `/compare?${query({ dataset, question_id, arm: arms })}`,
    ),
}

export const isStaticDemo = import.meta.env.VITE_DEMO_STATIC === '1'
export const api: typeof backendApi = isStaticDemo ? staticDemo : backendApi

/** "DIS_10k_2023.pdf|page_41|chunk_2" -> "DIS 10-K 2023 · p.41" */
export function shortPassage(id: string): string {
  const m = id.match(/^([A-Z.]+)_10k_(\d{4})\.pdf\|page_(\d+)\|chunk_(\d+)$/i)
  if (m) return `${m[1]} 10-K ${m[2]} · p.${m[3]}`
  return id
}

export function formatUsd(value: number | undefined | null): string {
  if (value === undefined || value === null) return '—'
  if (value === 0) return '$0'
  if (value < 0.01) return `$${value.toFixed(4)}`
  return `$${value.toFixed(3)}`
}

export function formatMs(value: number | undefined | null): string {
  if (value === undefined || value === null) return '—'
  if (value < 1000) return `${Math.round(value)} ms`
  return `${(value / 1000).toFixed(1)} s`
}
