import { useMemo, useState } from 'react'
import { COMPANY_NAMES, shortPassage, type GraphPath } from '../api'

interface Props {
  paths: GraphPath[]
  onOpenPassage: (passageId: string) => void
  cited?: Set<string>
  /** A passage to emphasise (for example the evidence row under the pointer). */
  highlight?: string | null
  /** Called with the passages behind the edge under the pointer, or null. */
  onHoverPassages?: (ids: string[] | null) => void
  compact?: boolean
}

interface Node {
  id: string
  layer: number
  row: number
  company: boolean
}
interface Edge {
  key: string
  from: string
  to: string
  relation: string
  passages: string[]
}

const NODE_W = 176
const NODE_H = 36
const PAD = 22

const TICKER_BY_NAME: Record<string, string> = Object.fromEntries(
  Object.entries(COMPANY_NAMES).map(([ticker, name]) => [name.toLowerCase(), ticker]),
)

/** The ticker if a graph node is one of our companies (by ticker or by name), else null. */
export function companyOf(node: string): string | null {
  if (node in COMPANY_NAMES) return node
  const low = node.toLowerCase()
  return TICKER_BY_NAME[low] ?? Object.entries(TICKER_BY_NAME).find(([name]) => low.startsWith(name))?.[1] ?? null
}

/** Every hop of every path in one diagram: nodes deduplicated, columns by distance from the path starts. */
function layout(paths: GraphPath[], col: number, rowGap: number) {
  const edges = new Map<string, Edge>()
  const outgoing = new Map<string, Set<string>>()
  const incoming = new Map<string, number>()
  const degree = new Map<string, number>()
  const ids = new Set<string>()
  for (const path of paths) {
    for (const hop of path) {
      ids.add(hop.from)
      ids.add(hop.to)
      const key = `${hop.from}\u0000${hop.relation}\u0000${hop.to}`
      const edge = edges.get(key) ?? { key, from: hop.from, to: hop.to, relation: hop.relation, passages: [] }
      if (!edge.passages.includes(hop.passage_id)) edge.passages.push(hop.passage_id)
      edges.set(key, edge)
      if (!outgoing.has(hop.from)) outgoing.set(hop.from, new Set())
      if (!outgoing.get(hop.from)!.has(hop.to)) {
        outgoing.get(hop.from)!.add(hop.to)
        incoming.set(hop.to, (incoming.get(hop.to) ?? 0) + 1)
        degree.set(hop.from, (degree.get(hop.from) ?? 0) + 1)
        degree.set(hop.to, (degree.get(hop.to) ?? 0) + 1)
      }
    }
  }
  const layer = new Map<string, number>()
  const starts = [...ids].filter((id) => !incoming.get(id))
  const queue = starts.length ? starts : [...ids].slice(0, 1)
  queue.forEach((id) => layer.set(id, 0))
  for (let i = 0; i < queue.length; i++) {
    for (const next of outgoing.get(queue[i]) ?? []) {
      if (!layer.has(next)) {
        layer.set(next, layer.get(queue[i])! + 1)
        queue.push(next)
      }
    }
  }
  for (const id of ids) if (!layer.has(id)) layer.set(id, 0)
  const columns = new Map<number, string[]>()
  for (const id of ids) {
    const l = layer.get(id)!
    if (!columns.has(l)) columns.set(l, [])
    columns.get(l)!.push(id)
  }
  const nodes = new Map<string, Node>()
  const tallest = Math.max(1, ...[...columns.values()].map((c) => c.length))
  for (const [l, column] of columns) {
    // Busiest nodes in the middle of their column, so edges cross less.
    column.sort((a, b) => (degree.get(b) ?? 0) - (degree.get(a) ?? 0) || a.localeCompare(b))
    const centred: string[] = []
    column.forEach((id, i) => (i % 2 ? centred.push(id) : centred.unshift(id)))
    const offset = (tallest - centred.length) / 2
    centred.forEach((id, row) => nodes.set(id, { id, layer: l, row: row + offset, company: companyOf(id) !== null }))
  }
  const width = PAD * 2 + Math.max(0, ...columns.keys()) * col + NODE_W
  const height = PAD * 2 + (tallest - 1) * rowGap + NODE_H
  return { nodes: [...nodes.values()], edges: [...edges.values()], width, height, byId: nodes }
}

function relationLabel(relation: string) {
  const text = relation.replace(/_/g, ' ').toLowerCase()
  return text.length > 22 ? text.slice(0, 21) + '…' : text
}

function nodeLabel(id: string) {
  const text = id in COMPANY_NAMES ? `${COMPANY_NAMES[id]} (${id})` : id
  return text.length > 24 ? text.slice(0, 23) + '…' : text
}

export function GraphPaths({ paths, onOpenPassage, cited, highlight, onHoverPassages, compact }: Props) {
  const nonEmpty = useMemo(() => paths.filter((p) => p.length > 0), [paths])
  const col = compact ? 250 : 300
  const rowGap = compact ? 54 : 62
  const { nodes, edges, width, height, byId } = useMemo(() => layout(nonEmpty, col, rowGap), [nonEmpty, col, rowGap])
  const [hover, setHover] = useState<string | null>(null)
  const [showList, setShowList] = useState(false)

  if (!nonEmpty.length) {
    return (
      <div className="graph-empty">
        <span className="graph-empty-icon" aria-hidden>
          ⌁
        </span>
        No relationship path. This system ranks passages by their text alone, without walking the graph.
      </div>
    )
  }

  const pos = (node: Node) => ({ x: PAD + node.layer * col, y: PAD + node.row * rowGap })
  const lit = (edge: Edge) => hover === edge.key || (!!highlight && edge.passages.includes(highlight))
  const anyLit = edges.some(lit)

  return (
    <div className={'graph' + (compact ? ' compact' : '')}>
      <div className="graph-canvas">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, Math.max(360, width * 0.7)), height: 'auto' }}
          role="img"
          aria-label="Relationship paths used for this answer"
        >
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0 L10 5 L0 10 z" className="graph-arrow" />
            </marker>
            <marker id="arrow-lit" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0 L10 5 L0 10 z" className="graph-arrow lit" />
            </marker>
          </defs>
          {edges.map((edge) => {
            const a = pos(byId.get(edge.from)!)
            const b = pos(byId.get(edge.to)!)
            const forward = b.x > a.x
            const x1 = forward ? a.x + NODE_W : a.x + NODE_W / 2
            const y1 = forward ? a.y + NODE_H / 2 : a.y + NODE_H
            const x2 = forward ? b.x : b.x + NODE_W / 2
            const y2 = forward ? b.y + NODE_H / 2 : b.y
            const mx = (x1 + x2) / 2
            const d = forward ? `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}` : `M${x1},${y1} Q${x1 + 60},${(y1 + y2) / 2} ${x2},${y2}`
            const on = lit(edge)
            const isCited = edge.passages.some((p) => cited?.has(p))
            return (
              <g
                key={edge.key}
                className={'graph-edge' + (on ? ' active' : anyLit ? ' dim' : '') + (isCited ? ' cited' : '')}
                onMouseEnter={() => {
                  setHover(edge.key)
                  onHoverPassages?.(edge.passages)
                }}
                onMouseLeave={() => {
                  setHover(null)
                  onHoverPassages?.(null)
                }}
                onClick={() => onOpenPassage(edge.passages[0])}
              >
                <title>{`${edge.from} ${edge.relation.replace(/_/g, ' ').toLowerCase()} ${edge.to}\n${edge.passages.length} supporting passage${edge.passages.length === 1 ? '' : 's'}: click to read`}</title>
                <path d={d} markerEnd={on ? 'url(#arrow-lit)' : 'url(#arrow)'} />
                <path d={d} className="graph-hit" />
                <g transform={`translate(${mx}, ${(y1 + y2) / 2 - 9})`} className="edge-label">
                  <text textAnchor="middle">{relationLabel(edge.relation)}</text>
                  {edge.passages.length > 1 && (
                    <text className="edge-count" textAnchor="middle" y={21}>
                      {edge.passages.length} filings
                    </text>
                  )}
                </g>
              </g>
            )
          })}
          {nodes.map((node) => {
            const { x, y } = pos(node)
            const touched = edges.some((e) => lit(e) && (e.from === node.id || e.to === node.id))
            return (
              <g key={node.id} className={'graph-node' + (node.company ? ' company' : '') + (touched ? ' active' : anyLit ? ' dim' : '')}>
                <title>{node.id}</title>
                <rect x={x} y={y} width={NODE_W} height={NODE_H} rx={NODE_H / 2} />
                <text x={x + NODE_W / 2} y={y + NODE_H / 2 + 4} textAnchor="middle">
                  {nodeLabel(node.id)}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
      <div className="graph-foot">
        <span className="legend">
          <span className="legend-node company" /> filer
          <span className="legend-node" /> entity
          <span className="legend-edge" /> relationship stated in a filing
        </span>
        <button className="text-btn" onClick={() => setShowList((v) => !v)}>
          {showList ? 'Hide' : 'Show'} {nonEmpty.length} path{nonEmpty.length === 1 ? '' : 's'} as text
        </button>
      </div>
      {showList && (
        <ol className="path-list">
          {nonEmpty.map((path, i) => (
            <li key={i}>
              {path.map((hop, j) => (
                <span key={j} className="hop">
                  {(j === 0 || hop.from !== path[j - 1].to) && (
                    <span className={'pill' + (companyOf(hop.from) ? ' pill-company' : '')}>{hop.from}</span>
                  )}
                  <button
                    className={'rel' + (cited?.has(hop.passage_id) ? ' cited' : '')}
                    title={`Supported by ${hop.passage_id}`}
                    onClick={() => onOpenPassage(hop.passage_id)}
                  >
                    {hop.relation.replace(/_/g, ' ').toLowerCase()} → <small>{shortPassage(hop.passage_id)}</small>
                  </button>
                  <span className={'pill' + (companyOf(hop.to) ? ' pill-company' : '')}>{hop.to}</span>
                </span>
              ))}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
