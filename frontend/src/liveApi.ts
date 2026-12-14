export interface LiveAnswer {
  cached?: boolean
  answer: string
  explanation: string
  licence: string
  evidence: { passage_id: string, snippet: string }[]
}

async function read(url: string, init: RequestInit = {}) {
  const response = await fetch(url, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(3000), ...init })
  if (!response.ok) throw new Error('Live service unavailable')
  return response.json()
}

export async function endpoint() {
  const { api } = await read('/live-endpoint.json')
  if (typeof api !== 'string' || !/^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/.test(api)) return null
  const health = await read(api + '/health')
  return health.mode === 'live' && health.dataset === 'finmultihopqa' && health.arm === 'hybrid' &&
    health.ready === true && health.budget?.exhausted === false ? api : null
}

export async function askLive(api: string, question: string): Promise<LiveAnswer> {
  const result = await read(api + '/ask', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({question}), signal: AbortSignal.timeout(125000),
  })
  if (result.status !== 'ok' || result.fallback || typeof result.answer !== 'string' ||
      typeof result.explanation !== 'string' || typeof result.licence !== 'string' ||
      !Array.isArray(result.evidence) || !result.evidence.every((e: LiveAnswer['evidence'][number]) =>
        typeof e?.passage_id === 'string' && typeof e.snippet === 'string')) throw new Error('Use saved answers')
  return result
}

export function answerLabel(cached: unknown) {
  if (cached === true) return 'Cached answer'
  if (cached === false) return 'Generated live'
  return 'Live service · generation or cache unknown'
}
