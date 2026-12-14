import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowRight, ChevronDown, Pause, Play } from 'lucide-react'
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

const STEPS = [
  {
    id: 'read',
    label: 'Read',
    text: 'Each filing is split into passages, and a model names the companies, assets and relations each passage describes.',
  },
  {
    id: 'link',
    label: 'Link',
    text: 'Those facts become a graph. Every edge, like Chevron to the Stabroek Block, points back to the passage it came from.',
  },
  {
    id: 'scope',
    label: 'Scope',
    text: 'For a question, retrieval is limited to the companies and fiscal years it names, then followed along graph paths between them.',
  },
  {
    id: 'answer',
    label: 'Answer',
    text: 'Claude answers only from the retrieved passages and cites each one. When a passage is missing, it says which part.',
  },
] as const
type Stage = (typeof STEPS)[number]['id']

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
      <div className="l-hero-grid" aria-hidden />
      <div className="l-wrap">
        <Reveal>
          <h1>
            What connects <CompanySelect value={a} onChange={setA} label="First company" /> and{' '}
            <CompanySelect value={b} onChange={setB} label="Second company" />?
          </h1>
        </Reveal>
        <Reveal delay={100}>
          <p className="l-lede">
            Crosshold reads SEC filings, links the companies, assets and deals they describe, and answers questions that
            span them. Every claim cites the filing passage it came from, so you can check it in a click.
          </p>
        </Reveal>

        <Reveal delay={200} className="l-product">
          <div className="l-product-map">
            <FilingMap story={story} focus={[a, b]} />
          </div>
          <div className="l-product-card" key={story?.question ?? a + b}>
            {story ? (
              <>
                <span className="l-card-kicker">Saved answer · cited</span>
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

function HowItWorks() {
  const [i, setI] = useState(0)
  const [playing, setPlaying] = useState(() => !reducedMotion())
  const [ref, seen] = useSeen<HTMLDivElement>(0.35)
  useEffect(() => {
    if (!playing || !seen) return
    const id = setTimeout(() => setI((x) => (x + 1) % STEPS.length), 4200)
    return () => clearTimeout(id)
  }, [i, playing, seen])
  const step = STEPS[i]

  return (
    <section id="how" className="l-section">
      <div className="l-wrap l-how">
        <Reveal className="l-how-text">
          <h2>How it finds the answer</h2>
          <p className="l-sub">
            Plain search looks for text that resembles the question. “What links Chevron and ExxonMobil?” resembles
            neither company’s filing, so it can find one side and miss the other. Crosshold follows the companies instead.
          </p>
          <ol className="l-step-list">
            {STEPS.map((s, k) => (
              <li key={s.id} className={k === i ? 'on' : ''}>
                <button
                  onClick={() => {
                    setI(k)
                    setPlaying(false)
                  }}
                >
                  <span>0{k + 1}</span>
                  {s.label}
                </button>
                {k === i && <p>{s.text}</p>}
              </li>
            ))}
          </ol>
        </Reveal>
        <Reveal delay={100} className="l-how-demo">
          <div ref={ref}>
            <FilingMap story={STABROEK} focus={['cvx', 'xom']} stage={step.id} />
            <div className="l-steps-bar">
              <div className="l-progress">
                {STEPS.map((s, k) => (
                  <span key={s.id} className={k < i ? 'done' : k === i ? (playing && seen ? 'run' : 'done') : ''} />
                ))}
              </div>
              <button className="l-icon" onClick={() => setPlaying((p) => !p)} aria-label={playing ? 'Pause' : 'Play'}>
                {playing ? <Pause size={15} /> : <Play size={15} />}
              </button>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- small isometric illustrations ---------- */

const M = iso(24)

function ArtHistory() {
  const slab = (k: string, x: number, i: number, tone: 'paper' | 'brand') =>
    M.box(k, { x: x - 0.9, y: 0.6, z: i * 0.56, w: 1.8, d: 1.8, h: 0.42, tone })
  const [ax, ay] = M.pt(1.5, 1.5, M.stackTop(2))
  const [bx, by] = M.pt(5.5, 1.5, M.stackTop(3))
  return (
    <svg className="iso" viewBox="-70 -60 240 210" style={{ maxWidth: 280 }} aria-hidden>
      {M.floor(7, 3)}
      {slab('a0', 1.5, 0, 'paper')}
      {slab('a1', 1.5, 1, 'paper')}
      {slab('b0', 5.5, 0, 'paper')}
      {slab('b1', 5.5, 1, 'paper')}
      <g className="iso-drop">{slab('b2', 5.5, 2, 'brand')}</g>
      <Pill x={ax} y={ay - 22} text="FY2022" small />
      <Pill x={bx} y={by - 22} text="FY2023" small on />
    </svg>
  )
}

function ArtClaim() {
  const C = iso(22)
  const rows = [0.9, 1.5, 2.1, 2.7, 3.3, 3.9, 4.5]
  const [px, py] = C.pt(3.6, 2.7, 0.9)
  return (
    <svg className="iso" viewBox="-120 -50 230 180" style={{ maxWidth: 280 }} aria-hidden>
      {C.box('s2', { x: 0.3, y: 0.3, z: 0, w: 4, d: 5.5, h: 0.12, tone: 'soft' })}
      {C.box('s1', { x: 0, y: 0, z: 0.16, w: 4, d: 5.5, h: 0.12, tone: 'paper' })}
      {rows.map((r, k) => (
        <path
          key={r}
          d={C.line([0.6, r, 0.28], [k === 3 ? 3.4 : 2.4 + (k % 3) * 0.4, r, 0.28])}
          className={'iso-text' + (k === 3 ? ' on' : '')}
        />
      ))}
      <Pill x={px + 40} y={py - 34} text="SO 10-K · p. 212" small on />
    </svg>
  )
}

function ArtMissing() {
  const [x, y] = M.pt(1, 1, 1.75)
  return (
    <svg className="iso" viewBox="-90 -60 180 150" style={{ maxWidth: 230 }} aria-hidden>
      {M.box('m0', { x: 0, y: 0, z: 0, w: 2, d: 2, h: 0.42, tone: 'paper' })}
      {M.box('m1', { x: 0, y: 0, z: 0.56, w: 2, d: 2, h: 0.42, tone: 'paper' })}
      <g className="iso-blink">{M.box('m2', { x: 0, y: 0, z: 1.12, w: 2, d: 2, h: 0.42, tone: 'ghost', dashed: true })}</g>
      <Pill x={x} y={y - 22} text="Not in the passages" small />
    </svg>
  )
}

const FEATURES = [
  {
    Art: ArtHistory,
    title: 'Filing history',
    text: 'Line up how successive filings describe the same business. Disney reported two segments in FY2022 and three in FY2023.',
    href: '#/history',
    cta: 'Open filing history',
  },
  {
    Art: ArtClaim,
    title: 'Evidence, one click away',
    text: 'Every cited claim opens the passage it came from, with the supporting words highlighted.',
    href: askHref(PASCAGOULA.question),
    cta: 'See a cited answer',
  },
  {
    Art: ArtMissing,
    title: 'Names what’s missing',
    text: 'When a passage the answer needs is not there, Crosshold says which part is missing instead of guessing.',
    href: '#/ask',
    cta: 'Ask a question',
  },
]

/* ---------- why trust it: scoreboard and every number ---------- */

// All values from results/: FinMultiHopQA scores_v2_retrieval.json (1,948 test questions),
// scores_v2_test_judged.json (360 judged) and Fin-RATE paper_comparison_retrieval.json (747 held out).
type Est = { v: number; lo: number; hi: number }
type Diff = Est & { verdict: 'win' | 'tie' | 'loss' }
const e = (v: number, lo: number, hi: number): Est => ({ v, lo, hi })
const d = (v: number, lo: number, hi: number, verdict: Diff['verdict']): Diff => ({ v, lo, hi, verdict })

const METRICS = [
  {
    id: 'recall',
    tab: 'Evidence found',
    meta: 'Recall@10 · FinMultiHopQA · 1,948 test questions',
    ours: e(58.4, 56.8, 60.0),
    filter: e(58.8, 57.2, 60.4),
    vector: e(43.0, 41.3, 44.7),
    vsVector: d(15.5, 14.0, 16.9, 'win'),
    vsFilter: d(-0.3, -0.8, 0.2, 'tie'),
  },
  {
    id: 'chain',
    tab: 'Whole chain',
    meta: 'Every gold passage in the top 10 · FinMultiHopQA · 1,948 test questions',
    ours: e(33.8, 31.8, 36.0),
    filter: e(34.4, 32.3, 36.5),
    vector: e(22.1, 20.3, 24.0),
    vsVector: d(11.7, 9.9, 13.5, 'win'),
    vsFilter: d(-0.6, -1.3, 0.2, 'tie'),
  },
  {
    id: 'fmqa',
    tab: 'Correct answers',
    meta: 'Fully correct, judged · FinMultiHopQA · 360 test questions',
    ours: e(14.4, 11.2, 18.5),
    filter: e(14.2, 10.9, 18.1),
    vector: e(8.6, 6.1, 12.0),
    vsVector: d(5.8, 2.7, 8.9, 'win'),
    vsFilter: d(0.3, -2.2, 2.8, 'tie'),
  },
  {
    id: 'finrate',
    tab: 'Fin-RATE answers',
    meta: 'Correct, judged with the paper’s prompt · Fin-RATE · 747 held-out questions',
    ours: e(10.3, 8.3, 12.7),
    filter: e(10.0, 8.1, 12.4),
    vector: e(6.8, 5.2, 8.9),
    vsVector: d(3.5, 1.8, 5.2, 'win'),
    vsFilter: d(0.3, -1.1, 1.6, 'tie'),
  },
] as const

const signed = (x: number) => (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(1)
const range = (x: Est) => `${signed(x.lo)} to ${signed(x.hi)}`

/* A 5 × 7 dot-matrix numeral face, drawn as squares. */
const GLYPHS: Record<string, string[]> = {
  '0': ['01110', '10001', '10001', '10001', '10001', '10001', '01110'],
  '1': ['00100', '01100', '00100', '00100', '00100', '00100', '01110'],
  '2': ['01110', '10001', '00001', '00010', '00100', '01000', '11111'],
  '3': ['11110', '00001', '00001', '01110', '00001', '00001', '11110'],
  '4': ['00010', '00110', '01010', '10010', '11111', '00010', '00010'],
  '5': ['11111', '10000', '11110', '00001', '00001', '10001', '01110'],
  '6': ['00110', '01000', '10000', '11110', '10001', '10001', '01110'],
  '7': ['11111', '00001', '00010', '00100', '01000', '01000', '01000'],
  '8': ['01110', '10001', '10001', '01110', '10001', '10001', '01110'],
  '9': ['01110', '10001', '10001', '01111', '00001', '00010', '01100'],
  '.': ['00', '00', '00', '00', '00', '11', '11'],
}

function DotNumber({ value, on }: { value: string; on?: boolean }) {
  const cell = 10
  let x = 0
  const cells: { x: number; y: number }[] = []
  for (const ch of value) {
    const g = GLYPHS[ch]
    if (!g) continue
    g.forEach((row, r) => [...row].forEach((bit, c) => bit === '1' && cells.push({ x: x + c * cell, y: r * cell })))
    x += (g[0].length + 1) * cell
  }
  return (
    <svg className={'l-dots' + (on ? ' on' : '')} viewBox={`0 0 ${x - cell} ${7 * cell}`} role="img" aria-label={value}>
      {cells.map((p, k) => (
        <rect key={k} x={p.x + 1} y={p.y + 1} width={cell - 2} height={cell - 2} rx={1.5} style={{ animationDelay: (p.x / 4 + p.y) * 4 + 'ms' }} />
      ))}
    </svg>
  )
}

const SYSTEMS = [
  { key: 'ours', name: 'Crosshold', note: 'company and year filter + graph paths' },
  { key: 'filter', name: 'Filter only', note: 'company and year filter, no graph' },
  { key: 'vector', name: 'Vector RAG', note: 'plain similarity search' },
] as const

function Scoreboard() {
  const [i, setI] = useState(0)
  const m = METRICS[i]
  return (
    <div className="l-board">
      <div className="l-board-top">
        <div className="l-seg" role="tablist" aria-label="Metric">
          {METRICS.map((x, k) => (
            <button key={x.id} role="tab" aria-selected={k === i} onClick={() => setI(k)}>
              {x.tab}
            </button>
          ))}
        </div>
        <span className="l-board-meta">{m.meta}</span>
      </div>
      <div className="l-board-cols" key={m.id}>
        {SYSTEMS.map((s) => {
          const x = m[s.key]
          return (
            <div key={s.key} className={'l-board-col' + (s.key === 'ours' ? ' ours' : '')}>
              <b>{s.name}</b>
              <span>{s.note}</span>
              <DotNumber value={x.v.toFixed(1)} on={s.key === 'ours'} />
              <small>95% CI {x.lo.toFixed(1)} to {x.hi.toFixed(1)}</small>
            </div>
          )
        })}
      </div>
      <div className="l-board-verdicts">
        <p>
          <em className="win">A clear win</em>
          <span>
            Crosshold minus vector RAG: <b>{signed(m.vsVector.v)}</b>, 95% CI <b>{range(m.vsVector)}</b>
          </span>
        </p>
        <p>
          <em className="tie">A statistical tie</em>
          <span>
            Crosshold minus filter only: <b>{signed(m.vsFilter.v)}</b>, 95% CI <b>{range(m.vsFilter)}</b>
          </span>
        </p>
      </div>
    </div>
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
    </span>
  ) : (
    <i>not run</i>
  )

function EveryNumber() {
  const rows = [
    { name: 'Crosshold', note: 'filter + graph paths', vals: METRICS.map((m) => m.ours) },
    { name: 'Filter only', note: 'company and year filter', vals: METRICS.map((m) => m.filter) },
    { name: 'Vector RAG', note: 'plain similarity search', vals: METRICS.map((m) => m.vector) },
    { name: 'Fin-RATE paper pipeline', note: 'top 5 whole sections, about 6× the text', vals: [null, null, null, e(20.6, 17.9, 23.7)] },
  ]
  const diffs = [
    { name: 'Crosshold minus vector RAG', vals: METRICS.map((m) => m.vsVector) },
    { name: 'Crosshold minus filter only', vals: METRICS.map((m) => m.vsFilter) },
    { name: 'Crosshold minus Fin-RATE paper pipeline', vals: [null, null, null, d(-10.3, -13.5, -7.1, 'loss')] },
  ]
  return (
    <>
      <div className="l-tcard">
        <h3>Held-out results, each system run once</h3>
        <div className="l-table-wrap">
          <table className="l-table">
            <thead>
              <tr>
                <th>System</th>
                {METRICS.map((m) => (
                  <th key={m.id} className="num">
                    {m.tab}
                  </th>
                ))}
              </tr>
            </thead>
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
            <thead>
              <tr>
                <th>Difference</th>
                {METRICS.map((m) => (
                  <th key={m.id} className="num">
                    {m.tab}
                  </th>
                ))}
              </tr>
            </thead>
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

function Trust() {
  return (
    <section id="trust" className="l-section l-trust">
      <div className="l-wrap">
        <Reveal>
          <p className="l-eyebrow">Benchmark · FinMultiHopQA and Fin-RATE</p>
          <h2>
            Graph vs vector RAG, <mark className="l-mark">measured in the open.</mark>
          </h2>
          <p className="l-sub">
            Three systems answered the same held-out questions from SEC filings, with the same answer model and the same
            judge. Crosshold clearly beats plain vector RAG. It ties a simple company and year filter, and we
            publish that as it came out.
          </p>
        </Reveal>
        <Reveal delay={100}>
          <Scoreboard />
        </Reveal>
        <Reveal delay={150} className="l-notes">
          <div>
            <b>Where it wins</b>
            <p>Every metric beats plain vector RAG, on paired tests over the same questions.</p>
          </div>
          <div>
            <b>Where it ties</b>
            <p>
              The company and year filter alone does as well. It drives most of the gain. The graph adds the visible
              path between companies, not extra recall.
            </p>
          </div>
          <div>
            <b>Where it loses</b>
            <p>
              Our run of the Fin-RATE paper’s own pipeline reads about six times more filing text. It answers 20.6%
              correctly against our 10.3%, at about five times the cost per answer.
            </p>
          </div>
        </Reveal>
      </div>
    </section>
  )
}

function Numbers() {
  return (
    <section id="numbers" className="l-section">
      <div className="l-wrap">
        <Reveal>
          <h2>Every number.</h2>
          <p className="l-sub">
            Percentages with 95% intervals. Differences are paired over the same questions. The judge saw the
            question, the reference and one answer, never which system wrote it.
          </p>
        </Reveal>
        <Reveal delay={100}>
          <EveryNumber />
          <a className="l-link" href="#/benchmarks">
            Explore every run in the app <ArrowRight size={16} />
          </a>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- page ---------- */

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
            <a href="#how" onClick={(e) => scrollTo(e, 'how')}>
              How it works
            </a>
            <a href="#trust" onClick={(e) => scrollTo(e, 'trust')}>
              Why trust it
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

        <section className="l-section l-features-section">
          <div className="l-wrap">
            <Reveal>
              <h2>Built for checking, not just asking</h2>
            </Reveal>
            <div className="l-features">
              {FEATURES.map(({ Art, title, text, href, cta }, k) => (
                <Reveal key={title} delay={k * 80} className="l-feature">
                  <div className="l-feature-art">
                    <Art />
                  </div>
                  <h3>{title}</h3>
                  <p>{text}</p>
                  <a className="l-link" href={href}>
                    {cta} <ArrowRight size={16} />
                  </a>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        <Trust />
        <Numbers />

        <section className="l-cta">
          <div className="l-wrap">
            <Reveal>
              <h2>Ask it something you’d have to check.</h2>
              <div className="l-cta-row">
                <a className="l-btn" href="#/ask">
                  Open Crosshold <ArrowRight size={18} />
                </a>
                <a className="l-btn l-btn-ghost" href="#/benchmarks">
                  View benchmarks
                </a>
              </div>
              <p className="l-disclaimer">
                Crosshold supports research and does not give investment advice. It knows only what the filings it has
                read say, so a missing link is not proof that none exists.
              </p>
            </Reveal>
          </div>
        </section>
      </main>

      <footer className="l-footer">
        <div className="l-wrap l-footer-inner">
          <span>Crosshold · Built on HydraDB and SelfGraph</span>
          <span>
            <a href="#/benchmarks">Benchmarks</a>
            <a href="#/history">Filing history</a>
            <a href="https://github.com/Meraj-08/crosshold">GitHub</a>
          </span>
        </div>
      </footer>
    </div>
  )
}
