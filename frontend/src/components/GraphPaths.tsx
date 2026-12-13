import { useMemo, useState } from 'react'
import { COMPANY_NAMES, shortPassage, type GraphPath, type Hop } from '../api'

interface Props {
  paths: GraphPath[]
  onOpenPassage: (passageId: string) => void
  cited?: Set<string>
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

const COL = 320
const ROW = 64
const NODE_W = 168
const NODE_H = 34
const PAD = 24

/** Every hop of every path in one diagram: nodes deduplicated, columns by distance from the path starts. */
function layout(paths: GraphPath[]) {
  const edges = new Map<string, Edge>()
  const outgoing = new Map<string, Set<string>>()
  const incoming = new Map<string, number>()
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
      }
    }
  }
  const layer = new Map<string, number>()
  const starts = [...ids].filter((id) => !incoming.get(id))
  const queue = starts.length ? starts : [...ids].slice(0, 1)
  queue.forEach((id) => layer.set(id, 0))
  for (let i = 0; i < queue.length; i++) {
    const id = queue[i]
    for (const next of outgoing.get(id) ?? []) {
      if (!layer.has(next)) {
        layer.set(next, layer.get(id)! + 1)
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
    column.sort()
    const offset = (tallest - column.length) / 2
    column.forEach((id, row) => nodes.set(id, { id, layer: l, row: row + offset, company: id in COMPANY_NAMES }))
  }
  const width = PAD * 2 + (Math.max(0, ...columns.keys()) * COL + NODE_W)
  const height = PAD * 2 + (tallest - 1) * ROW + NODE_H
  return { nodes: [...nodes.values()], edges: [...edges.values()], width, height, byId: nodes }
}

function relationLabel(relation: string) {
  const text = relation.replace(/_/g, ' ').toLowerCase()
  return text.length > 22 ? text.slice(0, 21) + '…' : text
}

function position(node: Node) {
  return { x: PAD + node.layer * COL, y: PAD + node.row * ROW }
}

function label(id: string) {
  const name = COMPANY_NAMES[id]
  const text = name ? `${name} (${id})` : id
  return text.length > 24 ? text.slice(0, 23) + '…' : text
}

export function GraphPaths({ paths, onOpenPassage, cited }: Props) {
  const nonEmpty = useMemo(() => paths.filter((p) => p.length > 0), [paths])
  const { nodes, edges, width, height, byId } = useMemo(() => layout(nonEmpty), [nonEmpty])
  const [hover, setHover] = useState<string | null>(null)

  if (!nonEmpty.length) {
    return <p className="muted small">No graph path. Vector arms retrieve passages without traversing the graph.</p>
  }
  return (
    <div className="graph">
      <div className="graph-canvas">
        <svg width={width} height={height} role="img" aria-label="Relationship paths used for this answer">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0 L10 5 L0 10 z" className="graph-arrow" />
            </marker>
          </defs>
          {edges.map((edge) => {
            const a = position(byId.get(edge.from)!)
            const b = position(byId.get(edge.to)!)
            const forward = b.x > a.x
            const x1 = forward ? a.x + NODE_W : a.x + NODE_W / 2
            const y1 = forward ? a.y + NODE_H / 2 : a.y + NODE_H
            const x2 = forward ? b.x : b.x + NODE_W / 2
            const y2 = forward ? b.y + NODE_H / 2 : b.y
            const mx = (x1 + x2) / 2
            const d = forward ? `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}` : `M${x1},${y1} Q${x1 + 60},${(y1 + y2) / 2} ${x2},${y2}`
            const active = hover === edge.key
            return (
              <g
                key={edge.key}
                className={'graph-edge' + (active ? ' active' : '')}
                onMouseEnter={() => setHover(edge.key)}
                onMouseLeave={() => setHover(null)}
                onClick={() => onOpenPassage(edge.passages[0])}
              >
                <path d={d} markerEnd="url(#arrow)" />
                <path d={d} className="graph-hit" />
                <title>{`${edge.relation} · ${edge.passages.length} passage${edge.passages.length === 1 ? '' : 's'}`}</title>
                <text x={mx} y={(y1 + y2) / 2 - 6} textAnchor="middle">
                  {relationLabel(edge.relation)}
                </text>
              </g>
            )
          })}
          {nodes.map((node) => {
            const { x, y } = position(node)
            return (
              <g key={node.id} className={'graph-node' + (node.company ? ' company' : '')}>
                <title>{node.id}</title>
                <rect x={x} y={y} width={NODE_W} height={NODE_H} rx={7} />
                <text x={x + NODE_W / 2} y={y + NODE_H / 2 + 4} textAnchor="middle">
                  {label(node.id)}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
      <ol className="path-list">
        {nonEmpty.map((path, i) => (
          <li key={i}>
            {path.map((hop: Hop, j) => (
              <span key={j} className="hop">
                {(j === 0 || hop.from !== path[j - 1].to) && (
                  <span className={'pill' + (hop.from in COMPANY_NAMES ? ' pill-company' : '')}>{hop.from}</span>
                )}
                <button
                  className={'rel' + (cited?.has(hop.passage_id) ? ' cited' : '')}
                  title={`Supported by ${hop.passage_id}`}
                  onClick={() => onOpenPassage(hop.passage_id)}
                >
                  {hop.relation.replace(/_/g, ' ').toLowerCase()} → <small>{shortPassage(hop.passage_id)}</small>
                </button>
                <span className={'pill' + (hop.to in COMPANY_NAMES ? ' pill-company' : '')}>{hop.to}</span>
              </span>
            ))}
          </li>
        ))}
      </ol>
    </div>
  )
}
