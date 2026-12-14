import { useEffect, useState } from 'react'
import { api, type Dataset, type Passage } from './api'

// One fetch per passage per session: the corpus does not change while the page is open.
const cache = new Map<string, Promise<Passage | null>>()

export function fetchPassage(dataset: Dataset, id: string): Promise<Passage | null> {
  const key = `${dataset}\u0000${id}`
  if (!cache.has(key)) {
    cache.set(
      key,
      api.evidence(dataset, id).then(
        (body) => body.passage,
        () => null,
      ),
    )
  }
  return cache.get(key)!
}

/** The passages for a list of ids, filled in as they arrive. */
export function usePassages(dataset: Dataset, ids: string[]): Record<string, Passage | null | undefined> {
  const [found, setFound] = useState<Record<string, Passage | null>>({})
  const key = ids.join('\u0001')
  useEffect(() => {
    let live = true
    for (const id of ids) {
      fetchPassage(dataset, id).then((p) => {
        if (live) setFound((prev) => (id in prev ? prev : { ...prev, [id]: p }))
      })
    }
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataset, key])
  return found
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ndash: '–', mdash: '—', rsquo: '’', lsquo: '‘', rdquo: '”', ldquo: '“' }

/** Filing text sometimes carries HTML entities (&amp;, &#8217;): show the characters they stand for. */
export function decodeEntities(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, name: string) => {
    if (name[0] === '#') {
      const code = name[1] === 'x' || name[1] === 'X' ? parseInt(name.slice(2), 16) : parseInt(name.slice(1), 10)
      return Number.isFinite(code) && code > 0 && code < 0x110000 ? String.fromCodePoint(code) : whole
    }
    return ENTITIES[name.toLowerCase()] ?? whole
  })
}

/** A short preview of a passage: prose only, tables summarised, whitespace collapsed. */
export function preview(text: string, length = 220): string {
  const lines = decodeEntities(text).split('\n')
  const prose = lines
    .filter((l) => !l.trimStart().startsWith('|'))
    .map((l) => l.replace(/^\s*#+\s*/, ''))
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim()
  const table = lines.some((l) => l.trimStart().startsWith('|'))
  const body = prose || (table ? 'Table only.' : text.replace(/\s+/g, ' ').trim())
  const cut = body.length > length ? body.slice(0, length).replace(/\s+\S*$/, '') + '…' : body
  return table && prose ? `${cut} · includes a table` : cut
}
