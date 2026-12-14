import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowRight, Check, ChevronDown, Pause, Play, Quote } from 'lucide-react'
import { iso } from './iso'
import '@fontsource-variable/newsreader/opsz.css'
import '../landing.css'

/* ---------- content: saved demo answers (src/demo.json) and results/ ---------- */

type Place = { id: string; label: string; x: number; y: number; kind: 'company' | 'asset'; floors?: number }

const PLACES: Place[] = [
  { id: 'cop', label: 'ConocoPhillips', x: 2, y: 2, kind: 'company', floors: 3 },
  { id: 'xom', label: 'ExxonMobil', x: 11, y: 2, kind: 'company', floors: 4 },
  { id: 'so', label: 'Southern Co.', x: 2, y: 11, kind: 'company', floors: 3 },
  { id: 'hes', label: 'Hess', x: 11, y: 11, kind: 'company', floors: 2 },
  { id: 'cvx', label: 'Chevron', x: 6.5, y: 6.5, kind: 'company', floors: 5 },
  { id: 'alba', label: 'Alba Unit', x: 2.2, y: 6.2, kind: 'asset' },
  { id: 'stabroek', label: 'Stabroek Block', x: 9.4, y: 4.2, kind: 'asset' },
  { id: 'pasc', label: 'Pascagoula refinery', x: 5, y: 10, kind: 'asset' },
]
const COMPANIES = PLACES.filter((p) => p.kind === 'company')
const byId = Object.fromEntries(PLACES.map((p) => [p.id, p]))

const LINKS: [string, string][] = [
  ['cop', 'alba'],
  ['alba', 'cvx'],
  ['cvx', 'stabroek'],
  ['stabroek', 'xom'],
  ['hes', 'stabroek'],
  ['so', 'pasc'],
  ['pasc', 'cvx'],
  ['hes', 'cvx'],
]

type Story = { question: string; answer: string[]; path: string[]; lit: string[]; cites: string[] }

const STABROEK: Story = {
  question: 'How did Hess connect Chevron and ExxonMobil at Stabroek in 2024?',
  answer: [
    'Chevron’s proposed acquisition of Hess faced arbitration over partners’ purchase rights on Guyana’s Stabroek Block',
    ', where ExxonMobil was developing oil projects',
    '.',
  ],
  path: ['cvx', 'stabroek', 'xom'],
  lit: ['hes'],
  cites: ['CVX 10-K 2024 · p. 104', 'XOM 10-K 2024 · p. 49'],
}
const ALBA: Story = {
  question: 'What links ConocoPhillips and Chevron in the Alba venture?',
  answer: ['ConocoPhillips operates the Alba Unit offshore Equatorial Guinea', '. Chevron reports a 32% nonoperating interest in the Alba field', '.'],
  path: ['cop', 'alba', 'cvx'],
  lit: [],
  cites: ['COP 10-K 2024 · p. 12', 'CVX 10-K 2024 · p. 14'],
}
const PASCAGOULA: Story = {
  question: 'How does Southern Company supply Chevron at Pascagoula?',
  answer: ['Southern’s Mississippi Power supplies electricity to the Pascagoula refinery through at least 2038', ', a refinery Chevron operates', '.'],
  path: ['so', 'pasc', 'cvx'],
  lit: [],
  cites: ['SO 10-K 2024 · p. 212', 'CVX 10-K 2024 · p. 18'],
}

const pairKey = (a: string, b: string) => [a, b].sort().join('|')
const PAIRS: Record<string, Story> = {
  [pairKey('cvx', 'xom')]: STABROEK,
  [pairKey('hes', 'xom')]: STABROEK,
  [pairKey('cvx', 'hes')]: STABROEK,
  [pairKey('cop', 'cvx')]: ALBA,
  [pairKey('so', 'cvx')]: PASCAGOULA,
}
const SUGGESTED: [string, string][] = [
  ['cvx', 'xom'],
  ['cop', 'cvx'],
  ['so', 'cvx'],
]

type Stage = 'read' | 'link' | 'scope' | 'answer'

/* ---------- helpers ---------- */

const askHref = (question: string) => '#/ask?' + new URLSearchParams({ q: question.trim() })
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

function useSeen<T extends Element>(threshold = 0.2) {
  const ref = useRef<T>(null)
  const [seen, setSeen] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          setSeen(true)
          io.disconnect()
        }
      },
      { threshold },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [threshold])
  return [ref, seen] as const
}

function Reveal({ children, delay = 0, className = '' }: { children: ReactNode; delay?: number; className?: string }) {
  const [ref, seen] = useSeen<HTMLDivElement>(0.1)
  return (
    <div ref={ref} className={'l-reveal ' + (seen ? 'in ' : '') + className} style={{ transitionDelay: delay + 'ms' }}>
      {children}
    </div>
  )
}

function scrollTo(e: { preventDefault(): void }, id: string) {
  e.preventDefault()
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' })
}

/** A label pill in SVG, centred on (x, y). */
function Pill({ x, y, text, on = false, small = false }: { x: number; y: number; text: string; on?: boolean; small?: boolean }) {
  const w = text.length * (small ? 6.2 : 6.9) + (small ? 18 : 24)
  const h = small ? 22 : 26
  return (
    <g className={'iso-pill' + (on ? ' on' : '')} transform={`translate(${x.toFixed(1)},${y.toFixed(1)})`}>
      <rect x={-w / 2} y={-h / 2} width={w} height={h} rx={h / 2} />
      <text textAnchor="middle" dy={small ? 4 : 4.5} fontSize={small ? 11 : 12.5}>
        {text}
      </text>
    </g>
  )
}

/* ---------- the isometric filing map ---------- */

const I = iso(34)

function FilingMap({ story, focus, stage = 'answer' }: { story: Story | null; focus: string[]; stage?: Stage }) {
  const showMore = stage !== 'read'
  const scoped = stage === 'scope' || stage === 'answer'
  const answered = stage === 'answer' ? story : null
  const inScope = new Set(scoped ? [...focus, ...(answered ? [...answered.path, ...answered.lit] : [])] : PLACES.map((p) => p.id))
  const lit = new Set(answered ? [...answered.path, ...answered.lit] : stage === 'scope' ? focus : [])
  const onPath = new Set(answered ? answered.path.slice(1).map((id, i) => pairKey(answered.path[i], id)) : [])
  const pathD = answered
    ? answered.path
        .map((id, i) => {
          const [x, y] = I.pt(byId[id].x, byId[id].y, 0)
          return (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1)
        })
        .join(' ')
    : ''
  const drawn = PLACES.filter((p) => showMore || p.kind === 'company').sort((a, b) => a.x + a.y - (b.x + b.y))
  const runKey = (story?.question ?? 'none') + stage + focus.join()
  const dim = (id: string) => (inScope.has(id) ? '' : ' dim')

  return (
    <svg className="iso iso-hero" viewBox="-410 -70 820 550" role="img" aria-label="Filing graph of five companies and the assets that connect them">
      {I.floor(13)}
      {showMore &&
        LINKS.map(([a, b]) => (
          <path
            key={a + b}
            d={I.line([byId[a].x, byId[a].y, 0], [byId[b].x, byId[b].y, 0])}
            className={'iso-link' + (onPath.has(pairKey(a, b)) ? ' on' : '') + (inScope.has(a) && inScope.has(b) ? '' : ' dim')}
          />
        ))}
      {answered && <path key={'flow' + runKey} d={pathD} className="iso-flow" pathLength={1} />}
      {drawn.map((p) => {
        const on = lit.has(p.id)
        const cls = 'iso-lift' + (on ? ' on' : '') + dim(p.id)
        if (p.kind === 'company') {
          return (
            <g key={p.id} className={cls}>
              {I.stack(p.id, p.x, p.y, p.floors!, on ? 'brand' : 'paper')}
            </g>
          )
        }
        return (
          <g key={p.id} className={cls}>
            {I.box(p.id + 't', { x: p.x - 0.8, y: p.y - 0.8, w: 1.6, d: 1.6, h: 0.18, tone: on ? 'brandSoft' : 'soft' })}
            {I.box(p.id + 'm', { x: p.x - 0.22, y: p.y - 0.22, z: 0.18, w: 0.44, d: 0.44, h: 1.1, tone: on ? 'brand' : 'paper' })}
          </g>
        )
      })}
      {answered && !reducedMotion() && (
        <circle key={'dot' + runKey} r="5" className="iso-dot">
          <animateMotion dur="1.8s" fill="freeze" path={pathD} />
        </circle>
      )}
      {drawn.map((p) => {
        const on = lit.has(p.id)
        const top = p.kind === 'company' ? I.stackTop(p.floors!) : 1.28
        const [x, y] = I.pt(p.x, p.y, top)
        return (
          <g key={p.id + 'label'} className={'iso-lift' + (on ? ' on' : '') + dim(p.id)}>
            <Pill x={x} y={y - (p.kind === 'company' ? 24 : 18)} text={p.label} on={on} small={p.kind === 'asset'} />
          </g>
        )
      })}
    </svg>
  )
}

function Typed({ parts }: { parts: string[] }) {
  const full = parts.join('')
  const [n, setN] = useState(() => (reducedMotion() ? full.length : 0))
  useEffect(() => {
    if (reducedMotion()) return
    const id = setInterval(() => {
      setN((c) => {
        if (c >= full.length) clearInterval(id)
        return Math.min(full.length, c + 2)
      })
    }, 16)
    return () => clearInterval(id)
  }, [full])
  // A citation marker appears once the clause it supports has been typed.
  const starts = parts.map((_, i) => parts.slice(0, i).join('').length)
  return (
    <>
      {parts.map((p, i) => {
        const start = starts[i]
        return (
          <span key={i}>
            {p.slice(0, Math.max(0, n - start))}
            {i < parts.length - 1 && n >= start + p.length && <sup className="l-sup">{i + 1}</sup>}
          </span>
        )
      })}
      {n < full.length && <span className="l-caret" />}
    </>
  )
}

/* ---------- hero: the question you can edit ---------- */

function CompanySelect({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <span className="l-pick">
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
        {COMPANIES.map((c) => (
          <option key={c.id} value={c.id}>
            {c.label}
          </option>
        ))}
      </select>
      <span className="l-pick-face" aria-hidden>
        {byId[value].label}
        <ChevronDown className="l-pick-chev" strokeWidth={2.6} />
      </span>
    </span>
  )
}

function Hero() {
  const [a, setA] = useState('cvx')
  const [b, setB] = useState('xom')
  const story = a === b ? null : (PAIRS[pairKey(a, b)] ?? null)

  return (
    <section className="l-hero">
      <div className="l-wrap">
        <Reveal>
          <h1>
            What connects <CompanySelect value={a} onChange={setA} label="First company" /> and{' '}
            <CompanySelect value={b} onChange={setB} label="Second company" />?
          </h1>
        </Reveal>
        <Reveal delay={100}>
          <p className="l-lede">
            Crosshold links the companies, assets and deals in SEC filings and answers across them, citing a passage for
            every claim.
          </p>
        </Reveal>

        <Reveal delay={200} className="l-product">
          <div className="l-product-map">
            <FilingMap story={story} focus={[a, b]} />
          </div>
          <div className="l-product-card" key={story?.question ?? a + b}>
            {story ? (
              <>
                <div className="l-demo-q">{story.question}</div>
                <p className="l-demo-a">
                  <Typed parts={story.answer} />
                </p>
                <div className="l-demo-cites">
                  {story.cites.map((c, k) => (
                    <span key={c} style={{ animationDelay: 1.1 + k * 0.15 + 's' }}>
                      <b>{k + 1}</b>
                      {c}
                    </span>
                  ))}
                </div>
                <a className="l-btn l-btn-wide" href={askHref(story.question)}>
                  Open the evidence <ArrowRight size={17} />
                </a>
              </>
            ) : (
              <>
                <span className="l-card-kicker">No saved path</span>
                <p className="l-demo-a">
                  {a === b
                    ? 'Pick two different companies.'
                    : `This demo has no saved answer linking ${byId[a].label} and ${byId[b].label}. Try one of these:`}
                </p>
                <div className="l-suggest">
                  {SUGGESTED.map(([x, y]) => (
                    <button
                      key={x + y}
                      onClick={() => {
                        setA(x)
                        setB(y)
                      }}
                    >
                      {byId[x].label} and {byId[y].label}
                      <ArrowRight size={15} />
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- how it works: a stepper on the same map ---------- */

/* ---------- how it finds the answer: a five-step trace of one question ---------- */

// Passages per company and fiscal year in the FinMultiHopQA corpus (data/finmultihopqa/corpus.jsonl).
const CORPUS: [string, string, number[]][] = [
  ['CVX', 'Chevron', [71, 85, 92]],
  ['XOM', 'ExxonMobil', [68, 89, 88]],
  ['COP', 'ConocoPhillips', [101, 103, 108]],
  ['SO', 'Southern Co.', [141, 147, 155]],
  ['DUK', 'Duke Energy', [114, 115, 88]],
  ['NEE', 'NextEra', [83, 83, 66]],
  ['GM', 'General Motors', [66, 61, 55]],
  ['DIS', 'Disney', [63, 45, 56]],
]
const YEARS = [2022, 2023, 2024]
const SCOPED = new Set(['CVX', 'XOM'])
const CORPUS_TOTAL = CORPUS.reduce((sum, [, , n]) => sum + n.reduce((a, b) => a + b, 0), 0)
const TOTAL_TEXT = CORPUS_TOTAL.toLocaleString('en-US')
const IN_SCOPE = CORPUS.filter(([t]) => SCOPED.has(t)).reduce((sum, [, , n]) => sum + n[2], 0)

const PIPE = [
  {
    id: 'read',
    label: 'Read',
    hint: 'filings into facts',
    title: 'Read every filing once',
    text: 'A model reads every passage of every 10-K and notes the companies, assets and deals it names.',
    spec: [
      ['Corpus', `${TOTAL_TEXT} passages, 8 companies, 2022–2024`],
      ['Extraction', 'Claude Sonnet 5.5'],
      ['Stored in', 'HydraDB'],
    ],
  },
  {
    id: 'link',
    label: 'Link',
    hint: 'facts into a graph',
    title: 'Link the facts into a graph',
    text: 'The facts become one graph, and every edge keeps the passage it came from.',
    spec: [
      ['Node', 'a company, asset, deal or segment'],
      ['Edge', 'a relation and its source passage'],
    ],
  },
  {
    id: 'scope',
    label: 'Scope',
    hint: 'only what is asked',
    title: 'Narrow to what the question names',
    text: 'Search runs only inside the companies and years the question names.',
    spec: [
      ['Searched', `${IN_SCOPE} of ${TOTAL_TEXT} passages`],
      ['Search', 'dense + BM25, reranked'],
      ['Kept', '50 candidates'],
    ],
  },
  {
    id: 'walk',
    label: 'Walk',
    hint: 'follow the link',
    title: 'Walk the graph between them',
    text: 'From those companies, the walk follows relations to the bridge between them.',
    spec: [
      ['Depth', 'up to 2 hops'],
      ['Moves up', 'at most 5 places'],
      ['Adds', 'at most 1 passage'],
    ],
  },
  {
    id: 'answer',
    label: 'Answer',
    hint: 'cite every claim',
    title: 'Answer only from what it found',
    text: 'Claude answers from the top passages, cites each claim, and says which part is missing when one is.',
    spec: [
      ['Model', 'Claude Sonnet 5.5'],
      ['Reads', '10 passages, 6,000 tokens'],
      ['Citations', 'dropped if not in those passages'],
    ],
  },
] as const
type PipeId = (typeof PIPE)[number]['id']

/* Isometric scenes for each step, drawn with the same kit as the hero map. */
const J = iso(30)
type P3 = [number, number, number]
const at = (p: P3, dy = 0) => {
  const [x, y] = J.pt(...p)
  return { x, y: y + dy }
}
const pop = (d: number) => ({ className: 'iso-pop', style: { ['--d' as string]: d } })

/** A filing page lying flat: a thin slab with text lines on top. */
function Page({ k, x, y, z = 0, w = 1.3, d = 1, tone = 'paper' as const, lines = 3 }: { k: string; x: number; y: number; z?: number; w?: number; d?: number; tone?: 'paper' | 'brand' | 'brandSoft'; lines?: number }) {
  return (
    <g>
      {J.box(k, { x, y, z, w, d, h: 0.1, tone })}
      {Array.from({ length: lines }, (_, i) => (
        <path key={i} className={'iso-text' + (tone === 'brand' ? ' on' : '')} d={J.line([x + 0.2, y + 0.25 + i * 0.25, z + 0.1], [x + w - 0.2 - (i === lines - 1 ? 0.35 : 0), y + 0.25 + i * 0.25, z + 0.1])} />
      ))}
    </g>
  )
}

function ReadArt() {
  const filings = { x: 2, y: 7 }
  const model = { x: 4.5, y: 4.5 }
  const db = { x: 7.2, y: 1.8 }
  const flow1 = J.line([filings.x + 0.9, filings.y - 0.9, 0.5], [model.x - 0.6, model.y + 0.6, 0.6])
  const flow2 = J.line([model.x + 0.9, model.y - 0.9, 0.6], [db.x - 0.6, db.y + 0.6, 0.6])
  const dbTop = at([db.x, db.y, J.stackTop(3)])
  const ents = ['Chevron · company', 'Hess · company', 'Chevron / Hess deal', 'Stabroek Block · asset', 'ExxonMobil · company']
  return (
    <div className="l-art l-art-iso">
      <svg className="iso iso-scene" viewBox="-250 -50 500 330" role="img" aria-label="Filings pass through Claude, and the facts it notes are stored in HydraDB">
        {J.floor(9)}
        <path d={flow1} className="iso-march" />
        <path d={flow2} className="iso-march" />
        <g {...pop(0)}>
          {Array.from({ length: 6 }, (_, i) => (
            <Page key={i} k={'f' + i} x={filings.x - 0.75 + (i % 2) * 0.06} y={filings.y - 0.6} z={i * 0.16} w={1.5} d={1.2} lines={i === 5 ? 3 : 0} />
          ))}
        </g>
        <g {...pop(1)}>
          {J.box('m', { x: model.x - 1, y: model.y - 1, w: 2, d: 2, h: 1.1, tone: 'brand' })}
          {J.box('m2', { x: model.x - 0.55, y: model.y - 0.55, z: 1.1, w: 1.1, d: 1.1, h: 0.22, tone: 'brandSoft' })}
        </g>
        <g {...pop(2)}>{J.stack('db', db.x, db.y, 3, 'brandSoft', 1.7, 0.36, 0.12)}</g>
        <Pill {...at([filings.x, filings.y, 1.1], -20)} text="10-K filings" />
        <Pill {...at([model.x, model.y, 1.32], -22)} text="Claude Sonnet 5.5" on />
        <Pill {...at([db.x, db.y, J.stackTop(3)], -22)} text="HydraDB" />
        {ents.map((t, i) => (
          <g key={t} {...pop(3 + i)}>
            <Pill x={dbTop.x + 4} y={dbTop.y + 70 + i * 30} text={t} small on={i === 2} />
          </g>
        ))}
      </svg>
      <p className="l-iso-foot">
        <b>{TOTAL_TEXT}</b> passages read once, before any question is asked
      </p>
    </div>
  )
}

function LinkArt() {
  const deal = { x: 1.5, y: 9.5 }
  const stab = { x: 5.5, y: 5.5 }
  const xom = { x: 9.5, y: 1.5 }
  const mid = (p: { x: number; y: number }, q: { x: number; y: number }) => ({ x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 })
  const others = [
    { x: 2.6, y: 2.6, to: stab },
    { x: 8.6, y: 8.6, to: deal },
    { x: 9.6, y: 7.2, to: xom },
  ]
  const edges = [
    { m: mid(deal, stab), src: 'CVX 10-K · p. 104', rel: 'rights dispute at', d: 3 },
    { m: mid(stab, xom), src: 'XOM 10-K · p. 49', rel: 'developed by', d: 6 },
  ]
  return (
    <div className="l-art l-art-iso">
      <svg className="iso iso-scene" viewBox="-300 -10 600 350" role="img" aria-label="The deal, the Stabroek Block and ExxonMobil linked, each edge holding its source page">
        {J.floor(11)}
        {others.map((o, i) => (
          <path key={'ol' + i} d={J.line([o.x, o.y, 0], [o.to.x, o.to.y, 0])} className="iso-link" />
        ))}
        {others.map((o, i) => (
          <g key={'o' + i} className="iso-ghosted">
            {J.box('o' + i, { x: o.x - 0.45, y: o.y - 0.45, w: 0.9, d: 0.9, h: 0.5, tone: 'soft' })}
          </g>
        ))}
        <path d={J.line([deal.x, deal.y, 0], [stab.x, stab.y, 0])} className="iso-edge" pathLength={1} style={{ ['--d' as string]: 2 }} />
        <path d={J.line([stab.x, stab.y, 0], [xom.x, xom.y, 0])} className="iso-edge" pathLength={1} style={{ ['--d' as string]: 5 }} />
        <g {...pop(0)}>{J.box('deal', { x: deal.x - 0.8, y: deal.y - 0.8, w: 1.6, d: 1.6, h: 0.8, tone: 'brand' })}</g>
        <g {...pop(1)}>
          {J.box('st', { x: stab.x - 0.8, y: stab.y - 0.8, w: 1.6, d: 1.6, h: 0.18, tone: 'brandSoft' })}
          {J.box('sm', { x: stab.x - 0.22, y: stab.y - 0.22, z: 0.18, w: 0.44, d: 0.44, h: 1.1, tone: 'brand' })}
        </g>
        <g {...pop(4)}>{J.stack('xom', xom.x, xom.y, 3, 'brand', 1.8, 0.4, 0.12)}</g>
        {edges.map(({ m, src, rel, d }) => (
          <g key={src} {...pop(d)}>
            <path d={J.line([m.x, m.y, 0], [m.x, m.y, 2.5])} className="iso-tether" />
            <Page k={src} x={m.x - 0.6} y={m.y - 0.45} z={2.5} w={1.2} d={0.9} tone="brandSoft" lines={2} />
            <Pill {...at([m.x, m.y, 2.6], -24)} text={src} small />
            <Pill {...at([m.x, m.y, 0], 26)} text={rel} small />
          </g>
        ))}
        <Pill {...at([deal.x, deal.y, 0.8], -20)} text="Chevron / Hess deal" on />
        <Pill {...at([stab.x, stab.y, 1.28], -18)} text="Stabroek Block" on />
        <Pill {...at([xom.x, xom.y, J.stackTop(3, 0.4, 0.12)], -22)} text="ExxonMobil" on />
      </svg>
      <p className="l-iso-foot">Every edge keeps the page it came from, so an answer can cite it.</p>
    </div>
  )
}

function ScopeArt() {
  const SX = 1.55
  const SY = 1.2
  const cells = CORPUS.flatMap(([ticker, name, n], r) => n.map((v, c) => ({ ticker, name, v, r, c, on: SCOPED.has(ticker) && c === 2 }))).sort(
    (p, q) => p.c * SX + p.r * SY - (q.c * SX + q.r * SY),
  )
  return (
    <div className="l-art l-art-iso">
      <p className="l-scope-q">
        How did Hess connect <mark>Chevron</mark> and <mark>ExxonMobil</mark> at Stabroek in <mark>2024</mark>?
      </p>
      <svg className="iso iso-scene" viewBox="-290 -60 500 340" role="img" aria-label="Passages per company and year; only Chevron and ExxonMobil in 2024 are searched">
        {J.box('base', { x: -0.3, y: -0.3, z: -0.3, w: 3 * SX + 0.3, d: 8 * SY + 0.3, h: 0.3, tone: 'paper' })}
        {cells.map((p) => (
          <g key={p.ticker + p.c} className={p.on ? 'iso-pop' : 'iso-dimmed'} style={{ ['--d' as string]: p.on ? 2 : 0 }}>
            {J.box(p.ticker + p.c, { x: p.c * SX, y: p.r * SY, w: 1.05, d: 0.85, h: p.v / 55, tone: p.on ? 'brand' : 'soft' })}
          </g>
        ))}
        <g className="iso-pop" style={{ ['--d' as string]: 4 }}>
          {J.box('frame', { x: 2 * SX - 0.18, y: -0.18, w: 1.41, d: SY + 0.85 + 0.36, h: 3.2, tone: 'ghost', dashed: true })}
        </g>
        {CORPUS.map(([ticker, name], r) => {
          const p = at([-0.35, r * SY + 0.45, 0])
          return (
            <text key={ticker} x={p.x} y={p.y + 4} textAnchor="end" className={'iso-label' + (SCOPED.has(ticker) ? ' on' : '')}>
              {name}
            </text>
          )
        })}
        {YEARS.map((y, c) => {
          const p = at([c * SX + 0.55, 8 * SY + 0.4, -0.3])
          return (
            <text key={y} x={p.x + 4} y={p.y + 16} className={'iso-label' + (c === 2 ? ' on' : '')}>
              FY{y}
            </text>
          )
        })}
      </svg>
      <p className="l-iso-foot">
        <b>{IN_SCOPE}</b> of {TOTAL_TEXT} passages searched · block height is passages per filing
      </p>
    </div>
  )
}

function WalkArt() {
  return (
    <div className="l-art l-art-walk">
      <FilingMap story={STABROEK} focus={['cvx', 'xom']} stage="answer" />
      <div className="l-walk-path">
        <span>Chevron</span>
        <ArrowRight size={13} />
        <span>Stabroek Block</span>
        <ArrowRight size={13} />
        <span>ExxonMobil</span>
        <em>2 hops</em>
      </div>
    </div>
  )
}

const READ = [true, false, false, true, false, false, false, false, false, false]
const READ_MARK = READ.map((on, k) => (on ? READ.slice(0, k + 1).filter(Boolean).length : 0))

function AnswerArt() {
  return (
    <div className="l-art l-art-answer">
      <div className="l-ans-card">
        <p className="l-ans-q">{STABROEK.question}</p>
        <p className="l-ans-a">
          Chevron’s proposed acquisition of Hess faced arbitration over partners’ purchase rights on Guyana’s Stabroek
          Block<sup>1</sup>, where ExxonMobil was developing oil projects<sup>2</sup>.
        </p>
        <ul className="l-ans-src">
          {STABROEK.cites.map((c, i) => (
            <li key={c} style={{ ['--i' as string]: i }}>
              <span>{i + 1}</span>
              {c}
              <em>
                <Check size={13} /> in the passages read
              </em>
            </li>
          ))}
        </ul>
      </div>
      <svg className="iso iso-scene iso-row" viewBox="-40 -50 330 250" role="img" aria-label="The ten passages read; the two cited ones are raised">
        {J.box('rail', { x: -0.3, y: -0.3, z: -0.25, w: 10 * 1.05 + 0.2, d: 1.5, h: 0.25, tone: 'paper' })}
        {READ.map((on, k) => (
          <g key={k} className={on ? 'iso-pop iso-raise' : 'iso-pop'} style={{ ['--d' as string]: k * 0.6 }}>
            <Page k={'r' + k} x={k * 1.05} y={0} z={on ? 0.45 : 0} w={0.85} d={0.9} tone={on ? 'brand' : 'paper'} lines={2} />
          </g>
        ))}
        {READ.map((on, k) => on && <Pill key={'p' + k} {...at([k * 1.05 + 0.42, 0.45, 0.6], -16)} text={String(READ_MARK[k])} on small />)}
      </svg>
      <p className="l-iso-foot">Top 10 passages, 6,000 tokens · a citation outside them is dropped</p>
    </div>
  )
}

const ART: Record<PipeId, () => ReactNode> = { read: ReadArt, link: LinkArt, scope: ScopeArt, walk: WalkArt, answer: AnswerArt }
const STEP_MS = 5200

function HowItWorks() {
  const [i, setI] = useState(0)
  const [playing, setPlaying] = useState(() => !reducedMotion())
  const [ref, seen] = useSeen<HTMLDivElement>(0.3)
  useEffect(() => {
    if (!playing || !seen) return
    const id = setTimeout(() => setI((x) => (x + 1) % PIPE.length), STEP_MS)
    return () => clearTimeout(id)
  }, [i, playing, seen])
  const step = PIPE[i]
  const Art = ART[step.id]

  return (
    <section id="how" className="l-section">
      <div className="l-wrap">
        <Reveal className="l-how-head">
          <span className="l-eyebrow">How it works</span>
          <h2>
            Plain search finds one side. <mark className="l-mark">Crosshold follows the link.</mark>
          </h2>
          <p className="l-sub">
            A question about two companies reads like neither company’s filing, so similarity search tends to find one
            side. Here is one question, step by step.
          </p>
        </Reveal>
        <Reveal delay={80}>
          <div className="l-pipe" ref={ref}>
            <div className="l-pipe-body">
              <div className="l-pipe-text" key={'t' + step.id}>
                <h3>{step.title}</h3>
                <p>{step.text}</p>
                <dl>
                  {step.spec.map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>
              </div>
              <div className="l-pipe-art" key={'a' + step.id}>
                <Art />
              </div>
            </div>
            <div className="l-steps" role="tablist" aria-label="Steps">
              {PIPE.map((s, k) => (
                <button
                  key={s.id}
                  role="tab"
                  aria-selected={k === i}
                  className={'l-step' + (k === i ? ' on' : k < i ? ' done' : '')}
                  onClick={() => {
                    setI(k)
                    setPlaying(false)
                  }}
                >
                  <span className={'l-step-bar' + (k === i && playing && seen ? ' run' : '')} style={{ ['--ms' as string]: STEP_MS + 'ms' }} />
                  <span className="l-step-n">{k + 1}</span>
                  <span className="l-step-label">
                    <b>{s.label}</b>
                    <small>{s.hint}</small>
                  </span>
                </button>
              ))}
              <button className="l-icon l-steps-play" onClick={() => setPlaying((p) => !p)} aria-label={playing ? 'Pause' : 'Play'}>
                {playing ? <Pause size={15} /> : <Play size={15} />}
              </button>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- filing history: Disney's segments, from the demo's two DIS passages ---------- */

const SEGMENTS = [
  { year: 'FY2022', cite: 'DIS 10-K FY2022', parts: ['Disney Media and Entertainment Distribution', 'Disney Parks, Experiences and Products'] },
  { year: 'FY2023', cite: 'DIS 10-K FY2023', parts: ['Entertainment', 'Sports', 'Experiences'] },
]

function History() {
  return (
    <section className="l-section l-history-section">
      <div className="l-wrap l-history">
        <Reveal>
          <span className="l-eyebrow">Filing history</span>
          <h2>
            See when a company <mark className="l-mark">redraws its own map.</mark>
          </h2>
          <p className="l-sub">Line up how each year’s filing describes the business, with the passage behind every change.</p>
          <a className="l-link" href="#/history">
            Open filing history <ArrowRight size={16} />
          </a>
        </Reveal>
        <Reveal delay={100} className="l-hist">
          <b className="l-hist-co">Disney’s reporting segments</b>
          {SEGMENTS.map((y, i) => (
            <div key={y.year} className={'l-hist-year' + (i ? ' on' : '')}>
              <span className="l-hist-label">{y.year}</span>
              <div className="l-hist-parts">
                {y.parts.map((name, k) => (
                  <span key={name} style={{ ['--k' as string]: k }}>
                    {name}
                  </span>
                ))}
              </div>
              <small>
                <Quote size={11} /> {y.cite}
              </small>
            </div>
          ))}
          <p className="l-hist-note">Two segments became three, and prior periods were recast.</p>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- benchmark: meters, head-to-head and every number ---------- */

// Every value is from results/: FinMultiHopQA scores_v2_retrieval.json (1,948 test questions) and
// scores_v2_test_judged.json (360 judged), Fin-RATE paper_comparison_retrieval.json (747 held out).
type Est = { v: number; lo: number; hi: number }
type Verdict = 'win' | 'tie' | 'loss'
type Diff = Est & { p: number; verdict: Verdict }
const e = (v: number, lo: number, hi: number): Est => ({ v, lo, hi })
const d = (v: number, lo: number, hi: number, p: number, verdict: Verdict): Diff => ({ v, lo, hi, p, verdict })

type Metric = {
  id: string
  tab: string
  meta: string
  scale: number
  ours: Est
  filter: Est
  vector: Est
  vsVector: Diff
  vsFilter: Diff
  h2h: { better: number; worse: number; same: number; n: number }
  said: string
}

const METRICS: Metric[] = [
  {
    id: 'recall',
    tab: 'Evidence found',
    meta: 'Recall@10 · FinMultiHopQA · 1,948 test questions',
    scale: 70,
    ours: e(58.4, 56.8, 60.0),
    filter: e(58.8, 57.2, 60.4),
    vector: e(43.0, 41.3, 44.7),
    vsVector: d(15.5, 14.0, 16.9, 1.6e-82, 'win'),
    vsFilter: d(-0.3, -0.8, 0.2, 0.204, 'tie'),
    h2h: { better: 721, worse: 143, same: 1084, n: 1948 },
    said: 'questions where Crosshold found more of the evidence than vector RAG',
  },
  {
    id: 'chain',
    tab: 'Whole chain',
    meta: 'Every needed passage in the top 10 · FinMultiHopQA · 1,948 test questions',
    scale: 40,
    ours: e(33.8, 31.8, 36.0),
    filter: e(34.4, 32.3, 36.5),
    vector: e(22.1, 20.3, 24.0),
    vsVector: d(11.7, 9.9, 13.5, 1.3e-33, 'win'),
    vsFilter: d(-0.6, -1.3, 0.2, 0.145, 'tie'),
    h2h: { better: 292, worse: 64, same: 1592, n: 1948 },
    said: 'questions where only Crosshold found every passage the answer needs',
  },
  {
    id: 'fmqa',
    tab: 'Correct answers',
    meta: 'Fully correct, judged blind · FinMultiHopQA · 360 test questions',
    scale: 20,
    ours: e(14.4, 11.2, 18.5),
    filter: e(14.2, 10.9, 18.1),
    vector: e(8.6, 6.1, 12.0),
    vsVector: d(5.8, 2.7, 8.9, 0.00026, 'win'),
    vsFilter: d(0.3, -2.2, 2.8, 0.827, 'tie'),
    h2h: { better: 27, worse: 6, same: 327, n: 360 },
    said: 'questions only Crosshold answered fully correctly',
  },
  {
    id: 'finrate',
    tab: 'Fin-RATE answers',
    meta: 'Correct, judged with the paper’s own prompt · Fin-RATE · 747 held-out questions',
    scale: 15,
    ours: e(10.3, 8.3, 12.7),
    filter: e(10.0, 8.1, 12.4),
    vector: e(6.8, 5.2, 8.9),
    vsVector: d(3.5, 1.8, 5.2, 8.9e-5, 'win'),
    vsFilter: d(0.3, -1.1, 1.6, 0.695, 'tie'),
    h2h: { better: 35, worse: 9, same: 703, n: 747 },
    said: 'questions only Crosshold answered correctly',
  },
  {
    id: 'mrr',
    tab: 'First right passage',
    meta: 'MRR@10 × 100 · FinMultiHopQA · 1,948 test questions',
    scale: 70,
    ours: e(55.0, 53.2, 56.7),
    filter: e(57.8, 56.0, 59.6),
    vector: e(40.5, 38.7, 42.3),
    vsVector: d(14.5, 12.7, 16.3, 6.9e-49, 'win'),
    vsFilter: d(-2.8, -3.8, -1.9, 1.4e-9, 'loss'),
    h2h: { better: 862, worse: 338, same: 748, n: 1948 },
    said: 'questions where Crosshold ranked the first right passage above vector RAG',
  },
]

const signed = (x: number) => (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(1)
const range = (x: Est) => `${signed(x.lo)} to ${signed(x.hi)}`
const pText = (p: number) => (p < 0.001 ? 'p < 0.001' : 'p ' + p.toFixed(3))

/* ---------- benchmarks: one bar chart per measure, bars from zero, 95% intervals ---------- */

type Bar = { name: string; x: Est; kind: 'ours' | 'base' | 'paper'; note?: string }
type Chart = { id: string; title: string; sub: string; scale: number; unit: string; bars: Bar[]; diffs: [string, Diff][]; wide?: boolean }

const metric = (id: string) => METRICS.find((m) => m.id === id)!
const three = (m: Metric, notes: string[] = []): Bar[] => [
  { name: 'Crosshold', x: m.ours, kind: 'ours', note: notes[0] },
  { name: 'Filter only', x: m.filter, kind: 'base', note: notes[1] },
  { name: 'Vector RAG', x: m.vector, kind: 'base', note: notes[2] },
]
const versus = (m: Metric): [string, Diff][] => [
  ['vector RAG', m.vsVector],
  ['filter only', m.vsFilter],
]

const CHARTS: Chart[] = [
  { id: 'recall', title: 'Evidence found', sub: 'Recall@10 · FinMultiHopQA · 1,948 questions', scale: 70, unit: '%', bars: three(metric('recall')), diffs: versus(metric('recall')) },
  { id: 'chain', title: 'Whole chain found', sub: 'All needed passages in top 10 · 1,948 questions', scale: 40, unit: '%', bars: three(metric('chain')), diffs: versus(metric('chain')) },
  { id: 'mrr', title: 'First right passage', sub: 'MRR@10 × 100 · FinMultiHopQA · 1,948 questions', scale: 70, unit: '', bars: three(metric('mrr')), diffs: versus(metric('mrr')) },
  { id: 'fmqa', title: 'Correct answers', sub: 'FinMultiHopQA · 360 questions, judged blind', scale: 20, unit: '%', bars: three(metric('fmqa')), diffs: versus(metric('fmqa')) },
  {
    id: 'finrate',
    title: 'Correct answers on Fin-RATE',
    sub: '747 held-out questions, judged with the paper’s prompt · filing text read per answer under each name',
    scale: 40,
    unit: '%',
    wide: true,
    bars: [
      ...three(metric('finrate'), ['8.3k tokens', '8.3k tokens', '8.0k tokens']),
      { name: 'Paper, VF+R', x: e(20.6, 17.9, 23.7), kind: 'paper', note: '51k tokens' },
      { name: 'Paper, BM25+R', x: e(31.0, 25.0, 37.7), kind: 'paper', note: '154k tokens · n\u00a0=\u00a0200' },
    ],
    diffs: [...versus(metric('finrate')), ['paper, VF+R', d(-10.3, -13.5, -7.1, 4.8e-10, 'loss')]],
  },
]

const WORD: Record<Verdict, string> = { win: 'Ahead', tie: 'Tie', loss: 'Behind' }

function BarChart({ c }: { c: Chart }) {
  const pct = (v: number) => (v / c.scale) * 100 + '%'
  const fmt = (v: number) => v.toFixed(1) + c.unit
  return (
    <figure className={'l-bc' + (c.wide ? ' wide' : '')}>
      <figcaption>
        <h3>{c.title}</h3>
        <p>{c.sub}</p>
      </figcaption>
      <div className="l-bc-plot">
        {c.bars.map((b, k) => (
          <div
            key={b.name}
            className={'l-bc-row ' + b.kind}
            style={{ ['--k' as string]: k }}
            title={`${b.name}: ${fmt(b.x.v)}, 95% CI ${fmt(b.x.lo)} to ${fmt(b.x.hi)}`}
          >
            <span className="l-bc-name">
              {b.name}
              {b.note && <small>{b.note}</small>}
            </span>
            <span className="l-bc-track">
              <i style={{ width: pct(b.x.v) }} />
              <s style={{ left: pct(b.x.lo), width: ((b.x.hi - b.x.lo) / c.scale) * 100 + '%' }} />
            </span>
            <em>{fmt(b.x.v)}</em>
          </div>
        ))}
      </div>
      <ul className="l-bc-diffs">
        {c.diffs.map(([who, x]) => (
          <li key={who} title={pText(x.p)}>
            <span>vs {who}</span>
            <span className="l-bc-num">
              <b>{signed(x.v)}</b>
              <small>{range(x)}</small>
            </span>
            <i className={x.verdict}>{WORD[x.verdict]}</i>
          </li>
        ))}
      </ul>
    </figure>
  )
}

function Benchmarks() {
  return (
    <section id="trust" className="l-section l-bench-section">
      <div className="l-wrap">
        <Reveal className="l-bench-head">
          <span className="l-eyebrow">Benchmarks</span>
          <h2>Ahead of vector RAG on every test.</h2>
          <p className="l-sub">
            Held-out questions over SEC filings. Same answer model, same passage budget, blind judge. The company and year
            filter alone ties with Crosshold, and the Fin-RATE paper’s pipeline answers more by reading far more text.
          </p>
        </Reveal>
        <div className="l-bc-list">
          {CHARTS.map((c) => (
            <Reveal key={c.id} className={c.wide ? 'l-bc-full' : ''}>
              <BarChart c={c} />
            </Reveal>
          ))}
        </div>
        <Reveal className="l-bench-foot">
          <p>
            Bars start at zero. Lines show the 95% bootstrap interval. Differences are in points, paired over the same
            questions; a tie means the interval crosses zero.
          </p>
          <div className="l-bench-links">
            <a className="l-link" href="#/benchmarks">
              Explore every run in the app <ArrowRight size={16} />
            </a>
          </div>
          <details className="l-tables">
            <summary>
              Show every number as a table <ChevronDown size={16} />
            </summary>
            <EveryNumber />
          </details>
        </Reveal>
      </div>
    </section>
  )
}


const cell = (x: Est | null) =>
  x ? (
    <>
      {x.v.toFixed(1)}
      <span>
        {x.lo.toFixed(1)} to {x.hi.toFixed(1)}
      </span>
    </>
  ) : (
    <i>not run</i>
  )

const dcell = (x: Diff | null) =>
  x ? (
    <span className={'l-diff ' + x.verdict}>
      {signed(x.v)}
      <span>{range(x)}</span>
      <span>{pText(x.p)}</span>
    </span>
  ) : (
    <i>not run</i>
  )

const onlyFinrate = <T,>(x: T) => METRICS.map((m) => (m.id === 'finrate' ? x : null))

function EveryNumber() {
  const rows = [
    { name: 'Crosshold', note: 'filter + graph paths', vals: METRICS.map((m) => m.ours) },
    { name: 'Filter only', note: 'company and year filter', vals: METRICS.map((m) => m.filter) },
    { name: 'Vector RAG', note: 'plain similarity search', vals: METRICS.map((m) => m.vector) },
    { name: 'Fin-RATE paper pipeline', note: 'VF+R, top 5 whole sections', vals: onlyFinrate(e(20.6, 17.9, 23.7)) },
    { name: 'Fin-RATE paper pipeline, BM25', note: 'BM25+R, 200-question sample', vals: onlyFinrate(e(31.0, 25.0, 37.7)) },
  ]
  const diffs = [
    { name: 'Crosshold minus vector RAG', vals: METRICS.map((m) => m.vsVector) },
    { name: 'Crosshold minus filter only', vals: METRICS.map((m) => m.vsFilter) },
    { name: 'Crosshold minus paper pipeline', vals: onlyFinrate(d(-10.3, -13.5, -7.1, 4.8e-10, 'loss')) },
    { name: 'Crosshold minus paper pipeline, BM25', vals: onlyFinrate(d(-20.5, -27.1, -13.9, 1.8e-8, 'loss')) },
  ]
  const head = (first: string) => (
    <thead>
      <tr>
        <th>{first}</th>
        {METRICS.map((m) => (
          <th key={m.id} className="num">
            {m.tab}
          </th>
        ))}
      </tr>
    </thead>
  )
  return (
    <>
      <div className="l-tcard">
        <h3>Held-out results, each system run once</h3>
        <div className="l-table-wrap">
          <table className="l-table">
            {head('System')}
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className={r.name === 'Crosshold' ? 'ours' : ''}>
                  <td>
                    <b>{r.name}</b>
                    <span>{r.note}</span>
                  </td>
                  {r.vals.map((v, k) => (
                    <td key={k} className="num">
                      {cell(v)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="l-tcard">
        <h3>Paired differences on the same questions, in points</h3>
        <div className="l-table-wrap">
          <table className="l-table">
            {head('Difference')}
            <tbody>
              {diffs.map((r) => (
                <tr key={r.name}>
                  <td>
                    <b>{r.name}</b>
                  </td>
                  {r.vals.map((v, k) => (
                    <td key={k} className="num">
                      {dcell(v)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}

const REPO = 'https://github.com/Meraj-08/crosshold'

const LATENCY: [string, number][] = [
  ['Vector RAG', 8.5],
  ['Crosshold', 20.8],
  ['Filter only', 29.9],
]

const FAQ: [string, ReactNode][] = [
  [
    'Why is it slower than plain search?',
    <>
      It narrows to the right companies and years and walks the graph before answering. Median seconds per answer in the
      judged run:
      <span className="l-lat">
        {LATENCY.map(([name, sec]) => (
          <span key={name} className={name === 'Crosshold' ? 'ours' : ''}>
            <b>{name}</b>
            <span className="track">
              <i style={{ width: (sec / 30) * 100 + '%' }} />
            </span>
            <em>{sec} s</em>
          </span>
        ))}
      </span>
    </>,
  ],
  [
    'Which companies does it cover?',
    'The filings in two benchmarks. FinMultiHopQA: ConocoPhillips, Chevron, Disney, Duke Energy, General Motors, NextEra Energy, Southern Co. and ExxonMobil. Fin-RATE: Valero, Phillips 66, Ralph Lauren, VF Corp. and FIGS.',
  ],
  ['Is it investment advice?', 'No. It knows only what the filings it has read say, so a missing link is not proof that none exists.'],
  [
    'Can I run it myself?',
    <>
      Yes. The code, the evaluation scripts and every result file are on <a href={REPO}>GitHub</a>.
    </>,
  ],
]

function Questions() {
  return (
    <section id="faq" className="l-section l-faq-section">
      <div className="l-wrap l-faq-grid">
        <Reveal>
          <h2>Questions worth asking.</h2>
          <p className="l-sub">
            Something missing?{' '}
            <a href={REPO + '/issues'}>Open an issue on GitHub.</a>
          </p>
        </Reveal>
        <Reveal delay={100} className="l-faq">
          {FAQ.map(([q, a], k) => (
            <details key={q} open={k === 0}>
              <summary>
                {q}
                <i aria-hidden />
              </summary>
              <p>{a}</p>
            </details>
          ))}
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- page ---------- */

const FOOTER: [string, [string, string][]][] = [
  ['Product', [['Ask a question', '#/ask'], ['Filing history', '#/history'], ['Benchmarks', '#/benchmarks']]],
  ['Method', [['How it works', '#how'], ['Benchmark', '#trust'], ['Questions', '#faq']]],
  ['Sources', [['Fin-RATE paper', 'https://arxiv.org/abs/2602.07294'], ['Datasets', REPO + '/tree/main/datasets'], ['Result files', REPO + '/tree/main/results']]],
  ['Project', [['GitHub', REPO], ['Reproduce the results', REPO + '/tree/main/evaluation']]],
]

// Footer links are numbered like citations, counting across columns.
const FOOTER_START = FOOTER.map((_, k) => FOOTER.slice(0, k).reduce((sum, [, links]) => sum + links.length, 0))

function Footer() {
  return (
    <footer className="l-footer">
      <div className="l-wrap">
        <div className="l-footer-cols">
          {FOOTER.map(([title, links], col) => (
            <div key={title}>
              <b>{title}</b>
              <ul>
                {links.map(([label, href], k) => {
                  const n = FOOTER_START[col] + k + 1
                  const local = href.startsWith('#') && !href.startsWith('#/')
                  return (
                    <li key={label}>
                      <a href={href} onClick={local ? (ev) => scrollTo(ev, href.slice(1)) : undefined}>
                        <span>[{n}]</span>
                        {label}
                      </a>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </div>
        <div className="l-footer-base">
          <span>Built on HydraDB and SelfGraph for the HydraDB “Prove It” hackathon, 2026.</span>
          <span>A research tool, not investment advice.</span>
        </div>
      </div>
    </footer>
  )
}

export function Landing() {
  return (
    <div className="landing">
      <header className="l-nav">
        <div className="l-nav-pill">
          <a className="l-brand" href="#/">
            <img src="/favicon.svg" alt="" width="22" height="22" />
            Crosshold
          </a>
          <nav aria-label="Site">
            <a href="#how" onClick={(ev) => scrollTo(ev, 'how')}>
              How it works
            </a>
            <a href="#trust" onClick={(ev) => scrollTo(ev, 'trust')}>
              Benchmark
            </a>
            <a href="#faq" onClick={(ev) => scrollTo(ev, 'faq')}>
              Questions
            </a>
          </nav>
          <a className="l-btn l-btn-sm" href="#/ask">
            Ask a question
          </a>
        </div>
      </header>

      <main>
        <Hero />
        <HowItWorks />

        <History />
        <Benchmarks />
        <Questions />

        <section className="l-cta">
          <div className="l-wrap">
            <Reveal>
              <h2>
                Every answer should <mark className="l-mark">stand on a filing.</mark>
              </h2>
              <div className="l-cta-row">
                <a className="l-btn" href="#/ask">
                  Ask a question <ArrowRight size={18} />
                </a>
                <a className="l-btn l-btn-ghost" href={REPO}>
                  View on GitHub
                </a>
              </div>
            </Reveal>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  )
}
