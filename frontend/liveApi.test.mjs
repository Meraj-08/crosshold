import { test } from 'node:test'
import assert from 'node:assert/strict'
import { staticDemo } from './src/staticDemo.ts'
import { endpoint, askLive, answerLabel } from './src/liveApi.ts'

const api = 'https://sample.trycloudflare.com'
test('only healthy endpoints receive live questions', async t => {
  const responses = [{ api }, { mode: 'live', dataset: 'finmultihopqa', arm: 'hybrid', ready: true, budget: { exhausted: false } },
    { status: 'ok', answer: 'Example', explanation: 'Reported', licence: 'CC', evidence: [] }]
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(responses.shift()))
  assert.equal(await endpoint(), api)
  assert.equal((await askLive(api, 'Revenue?')).answer, 'Example')
  assert.equal(fetch.mock.calls[2].arguments[0], api + '/ask')
})
test('offline, warming, exhausted, invalid endpoint and refusals use saved fallback', async t => {
  const responses = [{ api }, { ready: false }, { api }, { mode: 'live', dataset: 'finmultihopqa', arm: 'hybrid', ready: true, budget: { exhausted: true } },
    { api: 'https://untrusted.example' }, { status: 'capped', fallback: true }, 429]
  t.mock.method(globalThis, 'fetch', async () => {
    const value = responses.shift()
    if (!value) throw new Error('offline')
    return value === 429 ? new Response('', { status: 429 }) : Response.json(value)
  })
  for (let i = 0; i < 3; i++) assert.equal(await endpoint(), null)
  for (let i = 0; i < 2; i++) await assert.rejects(askLive(api, 'Revenue?'))
  await assert.rejects(endpoint())
})

test('only explicit boolean cache metadata identifies generation or replay', () => {
  assert.equal(answerLabel(false), 'Generated live')
  assert.equal(answerLabel(true), 'Cached answer')
  for (const value of [undefined, null, 'false', 0]) {
    assert.equal(answerLabel(value), 'Live service · generation or cache unknown')
  }
})

test('recorded mode serves the four Crosshold examples offline and rejects new questions', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error('offline') })
  const dataset = 'finmultihopqa'
  const { questions } = await staticDemo.questions(dataset)
  assert.equal(questions.length, 4)
  for (const { question } of questions) {
    const { answer } = await staticDemo.ask({ dataset, question })
    assert.equal(answer.arm, 'curated')
    assert.ok(answer.answer && answer.citations.length)
  }
  await assert.rejects(staticDemo.ask({ dataset, question: 'A new question' }), /saved question/)
  assert.equal(fetch.mock.callCount(), 0)
})

test('missing endpoint, wrong dataset and wrong arm never enable the live form', async t => {
  const ready = { mode: 'live', dataset: 'finmultihopqa', arm: 'hybrid', ready: true, budget: { exhausted: false } }
  const responses = [{}, { api }, { ...ready, dataset: 'finrate' }, { api }, { ...ready, arm: 'vector' }]
  t.mock.method(globalThis, 'fetch', async () => Response.json(responses.shift()))
  for (let i = 0; i < 3; i++) assert.equal(await endpoint(), null)
})

test('local endpoint middleware is available only in the static demo', async () => {
  const { default: config } = await import('./vite.config.ts')
  const plugin = config.plugins.find(p => p.name === 'local-live-endpoint')
  for (const mode of [undefined, '0', '1']) {
    const paths = []
    plugin.configureServer({
      config: { env: { VITE_DEMO_STATIC: mode } },
      middlewares: { use: path => paths.push(path) },
    })
    assert.deepEqual(paths, mode === '1' ? ['/live-endpoint.json'] : [])
  }
})
