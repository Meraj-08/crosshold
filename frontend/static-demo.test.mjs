import assert from 'node:assert/strict'
import test from 'node:test'
import { staticDemo as api } from './src/staticDemo.ts'

test('saved demo works offline', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw Error('Unexpected network call') })
  const dataset = 'finmultihopqa'
  assert.equal((await api.health()).engine.name, 'demo')
  assert.ok((await api.companies(dataset)).companies.some(c => c.company === 'DIS'))
  const { questions } = await api.questions(dataset)
  assert.equal(questions.length, 4)
  for (const { question_id, question } of questions) {
    const { answer } = await api.ask({ dataset, question, arm: 'curated' })
    assert.deepEqual((await api.compare(dataset, question_id)).answers, [answer])
    assert.deepEqual((await api.graph(dataset, question)).retrieval.graph_paths, answer.graph_paths)
    for (const id of answer.citations) {
      assert.ok((await api.evidence(dataset, id)).filing_reference.source_url.startsWith('https://www.sec.gov/'))
    }
  }
  await assert.rejects(api.ask({ dataset, question: 'Other' }), /saved questions/)
  const { periods } = await api.history(dataset, 'DIS', 'segments', '2023-01-01')
  assert.deepEqual(periods.map(p => p.public_as_of), [true, false])
  for (const [id, counts] of [[dataset, [1948, 360]], ['finrate', [747]]]) {
    const { benchmarks } = await api.benchmarks(id)
    assert.deepEqual(benchmarks.map(b => b.questions), counts)
    for (const { name } of benchmarks) {
      const { result } = await api.benchmark(id, name)
      assert.doesNotMatch(JSON.stringify(result), /answer_correct|answer_score/)
    }
  }
  assert.equal(fetch.mock.callCount(), 0)
})
