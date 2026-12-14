// Small isometric drawing kit for the landing page illustrations.
// Grid x runs down-right, y down-left, z up. Faces are flat fills (no gradients).

const COS = Math.cos(Math.PI / 6)

export type Tone = 'paper' | 'soft' | 'brand' | 'brandSoft' | 'ghost'

export const TONES: Record<Tone, { top: string; left: string; right: string; stroke: string }> = {
  paper: { top: '#ffffff', left: '#eef1f7', right: '#e2e7f0', stroke: '#cdd4e1' },
  soft: { top: '#f6f7fb', left: '#e7eaf2', right: '#d9dee9', stroke: '#c7cedc' },
  brand: { top: '#7884ff', left: '#5562f2', right: '#3b47d6', stroke: '#3b47d6' },
  brandSoft: { top: '#eef0ff', left: '#d9ddff', right: '#c4caff', stroke: '#8f98ff' },
  ghost: { top: 'none', left: 'none', right: 'none', stroke: '#9aa3b5' },
}

export function iso(s: number) {
  const pt = (x: number, y: number, z = 0): [number, number] => [(x - y) * COS * s, (x + y) * 0.5 * s - z * s]
  const pts = (list: [number, number, number][]) =>
    list
      .map(([x, y, z]) => pt(x, y, z))
      .map(([a, b]) => a.toFixed(1) + ',' + b.toFixed(1))
      .join(' ')
  const line = (a: [number, number, number], b: [number, number, number]) => {
    const [x1, y1] = pt(...a)
    const [x2, y2] = pt(...b)
    return `M${x1.toFixed(1)},${y1.toFixed(1)} L${x2.toFixed(1)},${y2.toFixed(1)}`
  }

  /** A cuboid with its minimum corner at (x, y, z). */
  const box = (
    key: string,
    { x, y, z = 0, w, d, h, tone = 'paper', dashed = false }: { x: number; y: number; z?: number; w: number; d: number; h: number; tone?: Tone; dashed?: boolean },
  ) => {
    const t = TONES[tone]
    const common = {
      stroke: t.stroke,
      strokeWidth: 1,
      strokeLinejoin: 'round' as const,
      strokeDasharray: dashed ? '4 3' : undefined,
    }
    return (
      <g key={key}>
        <polygon {...common} fill={t.left} points={pts([[x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h]])} />
        <polygon {...common} fill={t.right} points={pts([[x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h]])} />
        <polygon {...common} fill={t.top} points={pts([[x, y, z + h], [x + w, y, z + h], [x + w, y + d, z + h], [x, y + d, z + h]])} />
      </g>
    )
  }

  /** A platform with a faint grid on top, spanning [0, w] by [0, d]. */
  const floor = (w: number, d = w, depth = 0.6) => (
    <g>
      {box('floor', { x: 0, y: 0, z: -depth, w, d, h: depth, tone: 'paper' })}
      <g stroke="#edf0f6" strokeWidth="1">
        {Array.from({ length: w - 1 }, (_, i) => (
          <path key={'x' + i} d={line([i + 1, 0.05, 0], [i + 1, d - 0.05, 0])} />
        ))}
        {Array.from({ length: d - 1 }, (_, i) => (
          <path key={'y' + i} d={line([0.05, i + 1, 0], [w - 0.05, i + 1, 0])} />
        ))}
      </g>
    </g>
  )

  /** A stack of slabs centred on (cx, cy): a company's filings. */
  const stack = (key: string, cx: number, cy: number, n: number, tone: Tone = 'paper', size = 2, slab = 0.42, gap = 0.14) => (
    <g key={key}>
      {Array.from({ length: n }, (_, i) =>
        box(key + i, { x: cx - size / 2, y: cy - size / 2, z: i * (slab + gap), w: size, d: size, h: slab, tone }),
      )}
    </g>
  )

  const stackTop = (n: number, slab = 0.42, gap = 0.14) => n * (slab + gap) - gap

  return { pt, pts, line, box, floor, stack, stackTop }
}
