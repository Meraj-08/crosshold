import { useId, useMemo, useState } from 'react'
import { companyOf, COMPANY_NAMES, shortPassage, type GraphPath } from '../api'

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

const NODE_W = 184
const NODE_H = 36
const LABEL_H = 18
const PAD = 22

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

function relationLabel(relation: string, count: number) {
  const text = relation.replace(/_/g, ' ').toLowerCase()
  const cut = text.length > 20 ? text.slice(0, 19) + '…' : text
  return count > 1 ? `${cut} ×${count}` : cut
}

/** A passage id used as a graph node (the extractor's source link), not an entity named in a filing. */
function isDocument(id: string) {
  return /\.(pdf|htm|html|txt)\|page_/i.test(id)
}

function nodeLabel(id: string) {
  if (isDocument(id)) return shortPassage(id.replace(/\|chunk_\d+$/, '') + '|chunk_0')
  const text = id in COMPANY_NAMES ? `${COMPANY_NAMES[id]} (${id})` : id
  return text.length > 25 ? text.slice(0, 24) + '…' : text
}

/** Point at t on a cubic Bézier. */
function cubic(t: number, p0: number, p1: number, p2: number, p3: number) {
  const u = 1 - t
  return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3
}

export function GraphPaths({ paths, onOpenPassage, cited, highlight, onHoverPassages, compact }: Props) {
  const marker = useId()
  const nonEmpty = useMemo(() => paths.filter((p) => p.length > 0), [paths])
  const col = compact ? 280 : 340
  const rowGap = compact ? 58 : 66
  const { nodes, edges, width, height, byId } = useMemo(() => layout(nonEmpty, col, rowGap), [nonEmpty, col, rowGap])
  const [hover, setHover] = useState<string | null>(null)
  const [showList, setShowList] = useState(false)

  if (!nonEmpty.length) {
    return (
      <div className="graph-empty">
        <span className="graph-empty-icon" aria-hidden>
          ⌁
        </span>
        No relationship paths returned.
      </div>
    )
  }

  const pos = (node: Node) => ({ x: PAD + node.layer * col, y: PAD + node.row * rowGap })
  const lit = (edge: Edge) => hover === edge.key || (!!highlight && edge.passages.includes(highlight))
  const anyLit = edges.some(lit)

  // Edge geometry, with each label nudged down until it clears the labels already placed.
  const geometry = edges.map((edge) => {
    const a = pos(byId.get(edge.from)!)
    const b = pos(byId.get(edge.to)!)
    const forward = b.x > a.x
    const x1 = forward ? a.x + NODE_W : a.x + NODE_W / 2
    const y1 = forward ? a.y + NODE_H / 2 : a.y + NODE_H
    const x2 = forward ? b.x : b.x + NODE_W / 2
    const y2 = forward ? b.y + NODE_H / 2 : b.y
    const mx = (x1 + x2) / 2
    const d = forward
      ? `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`
      : `M${x1},${y1} Q${x1 + 60},${(y1 + y2) / 2} ${x2},${y2}`
    const text = relationLabel(edge.relation, edge.passages.length)
    const width = text.length * 6.1 + 16
    const lx = forward ? cubic(0.5, x1, mx, mx, x2) : x1 + 30
    const ly = forward ? cubic(0.5, y1, y1, y2, y2) : (y1 + y2) / 2
    return { edge, d, text, width, lx, ly }
  })
  const placed: typeof geometry = []
  for (const g of [...geometry].sort((p, q) => p.ly - q.ly || p.lx - q.lx)) {
    let moved = true
    while (moved) {
      moved = false
      for (const other of placed) {
        if (Math.abs(other.lx - g.lx) < (other.width + g.width) / 2 + 4 && Math.abs(other.ly - g.ly) < LABEL_H + 3) {
          g.ly = other.ly + LABEL_H + 3
          moved = true
        }
      }
    }
    placed.push(g)
  }

  return (
    <div className={'graph' + (compact ? ' compact' : '')}>
      <div className="graph-canvas">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, Math.max(360, width * 0.7)), height: 'auto' }}
          role="group"
          aria-label="Relationship paths used for this answer"
        >
          <defs>
            <marker
              id={marker}
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="7"
              markerHeight="7"
              orient="auto-start-reverse"
            >
              <path d="M0 0 L10 5 L0 10 z" className="graph-arrow" />
            </marker>
            <marker
              id={marker + '-lit'}
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="7"
              markerHeight="7"
              orient="auto-start-reverse"
            >
              <path d="M0 0 L10 5 L0 10 z" className="graph-arrow lit" />
            </marker>
          </defs>
          {geometry.map(({ edge, d }) => {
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
                <path d={d} markerEnd={'url(#' + marker + (on ? '-lit' : '') + ')'} />
                <path d={d} className="graph-hit" />
              </g>
            )
          })}
          {geometry.map(({ edge, text, width, lx, ly }) => {
            const on = lit(edge)
            const isCited = edge.passages.some((p) => cited?.has(p))
            return (
              <g
                key={'label' + edge.key}
                role="button"
                tabIndex={0}
                aria-label={edge.from + ' ' + text + ' ' + edge.to + '. Open passage'}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onOpenPassage(edge.passages[0])
                  }
                }}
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
                <g transform={`translate(${lx}, ${ly})`} className="edge-label">
                  <rect x={-width / 2} y={-LABEL_H / 2} width={width} height={LABEL_H} rx={LABEL_H / 2} />
                  <text textAnchor="middle" y={3.5}>
                    {text}
                  </text>
                </g>
              </g>
            )
          })}
          {nodes.map((node) => {
            const { x, y } = pos(node)
            const touched = edges.some((e) => lit(e) && (e.from === node.id || e.to === node.id))
            return (
              <g
                key={node.id}
                className={
                  'graph-node' +
                  (node.company ? ' company' : isDocument(node.id) ? ' doc' : '') +
                  (touched ? ' active' : anyLit ? ' dim' : '')
                }
              >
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
          <span>
            <span className="legend-node company" /> filer
          </span>
          <span>
            <span className="legend-node" /> entity
          </span>
          <span>
            <span className="legend-edge" /> relationship stated in a filing
          </span>
          {cited && cited.size > 0 && (
            <span>
              <span className="legend-edge cited" /> backs a cited passage
            </span>
          )}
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
