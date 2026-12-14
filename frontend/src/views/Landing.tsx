import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowRight, CalendarRange, Check, ChevronDown, CircleDashed, Pause, Play, Quote, Route } from 'lucide-react'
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
    title: 'Read every filing once',
    text: 'Each 10-K is split into passages. A model reads every passage and writes down the companies, assets and deals it names, and how they relate.',
    spec: [
      ['Corpus', `${TOTAL_TEXT} passages, 8 companies, 2022–2024`],
      ['Extraction', 'Claude Sonnet 5.5'],
      ['Stored in', 'HydraDB'],
    ],
  },
  {
    id: 'link',
    label: 'Link',
    title: 'Link the facts into a graph',
    text: 'The facts become one graph across every filing. Each edge keeps the id of the passage it came from, so any step between two companies can be checked.',
    spec: [
      ['Node', 'a company, asset, deal or segment'],
      ['Edge', 'a relation and its source passage'],
      ['Across', 'companies and fiscal years'],
    ],
  },
  {
    id: 'scope',
    label: 'Scope',
    title: 'Narrow to what the question names',
    text: 'The question names Chevron, ExxonMobil and 2024, so search runs only inside those filings: keyword and meaning search together, then a reranker.',
    spec: [
      ['Searched', `${IN_SCOPE} of ${TOTAL_TEXT} passages`],
      ['Search', 'dense + BM25, reranked'],
      ['Kept', '50 candidates'],
    ],
  },
  {
    id: 'walk',
    label: 'Walk',
    title: 'Walk the graph between them',
    text: 'From the companies named, the walk follows relations up to two hops. A passage it reaches can move up the list, and it can add a bridge passage the search missed.',
    spec: [
      ['Depth', 'up to 2 hops'],
      ['Moves up', 'at most 5 places'],
      ['Adds', 'at most 1 passage'],
    ],
  },
  {
    id: 'answer',
    label: 'Answer',
    title: 'Answer only from what it found',
    text: 'Claude reads the top passages and cites each claim. A citation that does not match a passage it was shown is dropped. When a part is missing, it says which.',
    spec: [
      ['Model', 'Claude Sonnet 5.5'],
      ['Reads', '10 passages, 6,000 tokens'],
      ['Citations', 'checked against those passages'],
    ],
  },
] as const
type PipeId = (typeof PIPE)[number]['id']

const DOCS = [
  {
    tag: 'CVX 10-K · FY2024',
    page: 'p. 104',
    text: [['Chevron', 1], ' discusses arbitration over a right of first refusal in the ', ['Hess', 1], ' ', ['Guyana', 1], ' agreement.'],
    triple: ['Chevron / Hess deal', 'subject to rights dispute at', 'Stabroek'],
  },
  {
    tag: 'XOM 10-K · FY2024',
    page: 'p. 49',
    text: [['ExxonMobil', 1], ' lists Yellowtail, Uaru and Whiptail as ', ['Stabroek', 1], ' developments.'],
    triple: ['Stabroek', 'developed by', 'ExxonMobil'],
  },
] as const

function ReadArt() {
  return (
    <div className="l-art l-art-read">
      {DOCS.map((doc, i) => (
        <div key={doc.tag} className="l-doc" style={{ ['--i' as string]: i }}>
          <div className="l-doc-head">
            <span>{doc.tag}</span>
            <span>{doc.page}</span>
          </div>
          <i className="l-doc-line" />
          <i className="l-doc-line short" />
          <p>
            {doc.text.map((t, j) =>
              typeof t === 'string' ? (
                t
              ) : (
                <mark key={j} style={{ ['--k' as string]: i * 6 + j }}>
                  {t[0]}
                </mark>
              ),
            )}
          </p>
          <i className="l-doc-line" />
          <div className="l-triple">
            <b>{doc.triple[0]}</b>
            <span>{doc.triple[1]}</span>
            <b>{doc.triple[2]}</b>
          </div>
        </div>
      ))}
    </div>
  )
}

const CHAIN = [
  { node: 'Chevron / Hess deal', kind: 'deal' },
  { edge: 'subject to rights dispute at', source: 'CVX 10-K 2024 · p. 104' },
  { node: 'Stabroek Block', kind: 'asset' },
  { edge: 'developed by', source: 'XOM 10-K 2024 · p. 49' },
  { node: 'ExxonMobil', kind: 'company' },
] as const

function LinkArt() {
  return (
    <div className="l-art l-art-link">
      {CHAIN.map((c, i) =>
        'node' in c ? (
          <div key={i} className="l-node" style={{ ['--i' as string]: i }}>
            <span className={'l-node-kind ' + c.kind}>{c.kind}</span>
            {c.node}
          </div>
        ) : (
          <div key={i} className="l-edge" style={{ ['--i' as string]: i }}>
            <i />
            <div>
              <b>{c.edge}</b>
              <span>
                <Quote size={11} /> {c.source}
              </span>
            </div>
          </div>
        ),
      )}
    </div>
  )
}

function ScopeArt() {
  return (
    <div className="l-art l-art-scope">
      <p className="l-scope-q">
        How did Hess connect <mark>Chevron</mark> and <mark>ExxonMobil</mark> at Stabroek in <mark>2024</mark>?
      </p>
      <div className="l-scope-grid">
        <span />
        {YEARS.map((y) => (
          <span key={y} className={'l-scope-year' + (y === 2024 ? ' on' : '')}>
            FY{y}
          </span>
        ))}
        {CORPUS.map(([ticker, name, n], r) => (
          <Fragment key={ticker}>
            <span className={'l-scope-co' + (SCOPED.has(ticker) ? ' on' : '')}>{name}</span>
            {n.map((v, c) => {
              const on = SCOPED.has(ticker) && c === 2
              return (
                <span key={c} className={'l-scope-cell' + (on ? ' on' : '')} style={{ ['--d' as string]: r * 3 + c }} title={`${name} FY${YEARS[c]}: ${v} passages`}>
                  {Array.from({ length: Math.round(v / 10) }, (_, q) => (
                    <i key={q} />
                  ))}
                </span>
              )
            })}
          </Fragment>
        ))}
      </div>
      <p className="l-scope-foot">
        <b>{IN_SCOPE}</b> of {TOTAL_TEXT} passages searched · each square is about 10 passages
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

function AnswerArt() {
  return (
    <div className="l-art l-art-answer">
      <p className="l-ans-q">{STABROEK.question}</p>
      <p className="l-ans-a">
        Chevron’s proposed acquisition of Hess faced arbitration over partners’ purchase rights on Guyana’s Stabroek Block
        <sup>1</sup>, where ExxonMobil was developing oil projects<sup>2</sup>.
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
            “How did Hess connect Chevron and ExxonMobil?” reads like neither company’s filing, so similarity search tends to
            find one side and miss the other. Here is the same question, step by step.
          </p>
        </Reveal>
        <Reveal delay={80}>
          <div className="l-pipe" ref={ref}>
            <div className="l-pipe-tabs" role="tablist">
              {PIPE.map((s, k) => (
                <button
                  key={s.id}
                  role="tab"
                  aria-selected={k === i}
                  className={k === i ? 'on' : k < i ? 'done' : ''}
                  onClick={() => {
                    setI(k)
                    setPlaying(false)
                  }}
                >
                  <span className="l-pipe-n">0{k + 1}</span>
                  {s.label}
                  <span className={'l-pipe-bar' + (k === i && playing && seen ? ' run' : '')} style={{ ['--ms' as string]: STEP_MS + 'ms' }} />
                </button>
              ))}
              <button className="l-icon" onClick={() => setPlaying((p) => !p)} aria-label={playing ? 'Pause' : 'Play'}>
                {playing ? <Pause size={15} /> : <Play size={15} />}
              </button>
            </div>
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

const VERDICT: Record<Verdict, string> = { win: 'A clear win', tie: 'A statistical tie', loss: 'A small loss' }
const signed = (x: number) => (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(1)
const range = (x: Est) => `${signed(x.lo)} to ${signed(x.hi)}`
const pText = (p: number) => (p < 0.001 ? 'p < 0.001' : 'p ' + p.toFixed(3))
const count = (n: number) => n.toLocaleString('en-US')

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

function DotNumber({ value, on, className = '' }: { value: string; on?: boolean; className?: string }) {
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
    <svg className={'l-dots ' + className + (on ? ' on' : '')} viewBox={`0 0 ${x - cell} ${7 * cell}`} role="img" aria-label={value}>
      {cells.map((p, k) => (
        <rect key={k} x={p.x + 1} y={p.y + 1} width={cell - 2} height={cell - 2} rx={1.5} style={{ animationDelay: (p.x / 4 + p.y) * 4 + 'ms' }} />
      ))}
    </svg>
  )
}

/* A segmented bar from zero: solid to the estimate, soft cells across the 95% interval. */
const CELLS = 25
function Meter({ x, scale, on }: { x: Est; scale: number; on?: boolean }) {
  const at = (v: number) => Math.round((v / scale) * CELLS)
  const [lo, mid, hi] = [at(x.lo), at(x.v), at(x.hi)]
  return (
    <div className={'l-meter' + (on ? ' on' : '')} aria-hidden>
      {Array.from({ length: CELLS }, (_, i) => (
        <i key={i} className={i < lo ? 'lit' : i < mid ? 'lit soft' : i < hi ? 'ci' : ''} style={{ animationDelay: i * 16 + 'ms' }} />
      ))}
    </div>
  )
}

const SYSTEMS = [
  { key: 'ours', name: 'Crosshold', note: 'filter + graph paths' },
  { key: 'filter', name: 'Filter only', note: 'company and year, no graph' },
  { key: 'vector', name: 'Vector RAG', note: 'plain similarity search' },
] as const

function Scoreboard() {
  const [i, setI] = useState(0)
  const m = METRICS[i]
  const h = m.h2h
  return (
    <div className="l-board">
      <div className="l-board-top">
        <div className="l-seg" role="tablist" aria-label="Measure">
          {METRICS.map((x, k) => (
            <button key={x.id} role="tab" aria-selected={k === i} onClick={() => setI(k)}>
              {x.tab}
            </button>
          ))}
        </div>
        <span className="l-board-meta">{m.meta}</span>
      </div>

      <div className="l-board-grid" key={m.id}>
        <div className="l-rows">
          {SYSTEMS.map((s) => {
            const x = m[s.key]
            return (
              <div key={s.key} className={'l-row' + (s.key === 'ours' ? ' ours' : '')}>
                <div className="l-row-name">
                  <b>{s.name}</b>
                  <span>{s.note}</span>
                </div>
                <Meter x={x} scale={m.scale} on={s.key === 'ours'} />
                <div className="l-row-num">
                  <DotNumber value={x.v.toFixed(1)} on={s.key === 'ours'} />
                  <small>
                    {x.lo.toFixed(1)} to {x.hi.toFixed(1)}
                  </small>
                </div>
              </div>
            )
          })}
          <p className="l-scale">
            <span>0</span>
            From zero · soft cells show the 95% interval
            <span>{m.scale}</span>
          </p>
        </div>

        <aside className="l-stat">
          <DotNumber value={String(h.better)} on className="big" />
          <p>
            {m.said}. <b>{count(h.worse)}</b> went the other way and <b>{count(h.same)}</b> tied, out of{' '}
            {count(h.n)}.
          </p>
          <ul className="l-verdicts">
            {(
              [
                ['vector RAG', m.vsVector],
                ['filter only', m.vsFilter],
              ] as const
            ).map(([who, x]) => (
              <li key={who}>
                <em className={x.verdict}>{VERDICT[x.verdict]}</em>
                <span>
                  vs {who}: <b>{signed(x.v)}</b>, 95% CI {range(x)}
                </span>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </div>
  )
}

function Trust() {
  return (
    <section id="trust" className="l-section l-trust">
      <div className="l-wrap">
        <Reveal>
          <p className="l-eyebrow">Benchmark · FinMultiHopQA and Fin-RATE</p>
          <h2>
            Ahead of vector RAG on every test. <mark className="l-mark">And every answer shows its source.</mark>
          </h2>
          <p className="l-sub">
            Three systems answered the same held-out questions from SEC filings, with the same answer model and the
            same blind judge. Crosshold beats plain vector RAG on every measure. A company and year filter alone does
            as well, and we publish that as it came out.
          </p>
        </Reveal>
        <Reveal delay={100}>
          <Scoreboard />
        </Reveal>
        <Reveal delay={150} className="l-notes">
          <div>
            <b>
              <i className="win" />
              Where it wins
            </b>
            <p>Every measure beats plain vector RAG, on paired tests over the same questions.</p>
          </div>
          <div>
            <b>
              <i className="tie" />
              Where it ties
            </b>
            <p>
              The company and year filter alone finds as much evidence and answers as well. The graph adds the path
              you can see between companies.
            </p>
          </div>
          <div>
            <b>
              <i className="loss" />
              Where it loses
            </b>
            <p>
              It ranks the first right passage slightly lower than the filter alone. The Fin-RATE paper’s own
              pipeline answers twice as often correctly, by reading about six times the filing text.
            </p>
          </div>
        </Reveal>
        <Reveal delay={200} className="l-trust-links">
          <a className="l-btn l-btn-ghost" href="#numbers" onClick={(ev) => scrollTo(ev, 'numbers')}>
            See every number <ArrowRight size={17} />
          </a>
          <a className="l-link" href="#/benchmarks">
            Explore every run in the app <ArrowRight size={16} />
          </a>
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- every number ---------- */

const PRICE = [
  { name: 'Crosshold', note: 'filter + graph paths', acc: e(10.3, 8.3, 12.7), tokens: 8321, cost: 0.023, kind: 'ours' },
  { name: 'Filter only', note: 'company and year filter', acc: e(10.0, 8.1, 12.4), tokens: 8291, cost: 0.023, kind: '' },
  { name: 'Vector RAG', note: 'plain similarity search', acc: e(6.8, 5.2, 8.9), tokens: 8026, cost: 0.022, kind: '' },
  { name: 'Paper pipeline', note: 'VF+R, top 5 whole sections', acc: e(20.6, 17.9, 23.7), tokens: 51141, cost: 0.109, kind: 'paper' },
  { name: 'Paper pipeline, BM25', note: 'BM25+R, 200-question sample', acc: e(31.0, 25.0, 37.7), tokens: 153659, cost: 0.316, kind: 'paper' },
]

function PriceChart() {
  const cols = [
    { title: 'Correct answers', max: 40, val: (r: (typeof PRICE)[number]) => r.acc.v, label: (r: (typeof PRICE)[number]) => r.acc.v.toFixed(1) + '%' },
    { title: 'Filing text per answer', max: 160000, val: (r: (typeof PRICE)[number]) => r.tokens, label: (r: (typeof PRICE)[number]) => (r.tokens / 1000).toFixed(1) + 'k tokens' },
    { title: 'Cost per answer', max: 0.35, val: (r: (typeof PRICE)[number]) => r.cost, label: (r: (typeof PRICE)[number]) => '$' + r.cost.toFixed(3) },
  ]
  return (
    <div className="l-tcard l-price">
      <h3>What more filing text buys on Fin-RATE</h3>
      <p className="l-price-sub">
        The paper’s pipelines read whole filing sections. They answer two to three times as often correctly, and read 6
        to 18 times the text at 5 to 14 times the cost per answer. Same answer model and judge for every row.
      </p>
      <div className="l-price-grid" role="table">
        <div className="l-price-head" role="row">
          <span role="columnheader">System</span>
          {cols.map((c) => (
            <span key={c.title} role="columnheader">
              {c.title}
            </span>
          ))}
        </div>
        {PRICE.map((r) => (
          <div key={r.name} className={'l-price-row ' + r.kind} role="row">
            <span role="cell">
              <b>{r.name}</b>
              <small>{r.note}</small>
            </span>
            {cols.map((c, k) => (
              <span key={c.title} role="cell" className="l-hbar">
                <span className="track">
                  <i style={{ width: (c.val(r) / c.max) * 100 + '%' }} />
                  {k === 0 && (
                    <s style={{ left: (r.acc.lo / c.max) * 100 + '%', width: ((r.acc.hi - r.acc.lo) / c.max) * 100 + '%' }} />
                  )}
                </span>
                <em>{c.label(r)}</em>
              </span>
            ))}
          </div>
        ))}
      </div>
      <p className="l-price-foot">Lines on the first column show the 95% interval. The BM25 pipeline was judged on a 200-question sample, so its interval is wider.</p>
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

const METHOD = [
  { title: 'Held out', text: 'Tuning used a separate development split. Every number here is from questions the system never saw while it was built.' },
  { title: 'Same model, same budget', text: 'Every system answers with Claude Sonnet 5.5 from the same number of retrieved passages.' },
  { title: 'Blind judge', text: 'Answers are shuffled and deduplicated before judging, so the judge never knows which system wrote one.' },
  { title: 'Paired statistics', text: 'Every difference is paired over the same questions and shown with its 95% interval and p-value.' },
]

function Numbers() {
  return (
    <section id="numbers" className="l-section">
      <div className="l-wrap">
        <Reveal>
          <h2>Every number.</h2>
          <p className="l-sub">Percentages with 95% intervals, the paired differences behind every verdict, and the losses.</p>
        </Reveal>
        <Reveal delay={80} className="l-method">
          {METHOD.map((m, k) => (
            <div key={m.title}>
              <span>{String(k + 1).padStart(2, '0')}</span>
              <b>{m.title}</b>
              <p>{m.text}</p>
            </div>
          ))}
        </Reveal>
        <Reveal delay={100}>
          <EveryNumber />
        </Reveal>
        <Reveal delay={100}>
          <PriceChart />
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- plain answers vs checked answers ---------- */

const COMPARE = [
  {
    plain: 'A confident paragraph.',
    Icon: Route,
    ours: (
      <>
        A <mark>path you can follow</mark>: one company, the asset or deal, then the other company, each link from a
        filing.
      </>
    ),
  },
  {
    plain: 'Sources you still have to find.',
    Icon: Quote,
    ours: (
      <>
        <mark>Numbered citations</mark> to the filing and page, one click from each claim.
      </>
    ),
  },
  {
    plain: 'Mixes up companies and years.',
    Icon: CalendarRange,
    ours: (
      <>
        Search <mark>scoped to the right company and fiscal year</mark> before it reads a word.
      </>
    ),
  },
  {
    plain: 'Fills a gap with a guess.',
    Icon: CircleDashed,
    ours: (
      <>
        <mark>Says which part is missing</mark> when the filings it read do not cover it.
      </>
    ),
  },
]

function Compare() {
  return (
    <section className="l-section l-compare-section">
      <div className="l-wrap">
        <Reveal>
          <h2>
            An answer is only as good as <mark className="l-mark">its sources.</mark>
          </h2>
          <p className="l-sub">
            Analysts check every figure. An answer that cannot be traced to a filing creates work instead of saving it.
            Crosshold is built the other way round.
          </p>
        </Reveal>
        <Reveal delay={100} className="l-compare">
          <div className="l-compare-head">
            <span>A typical chatbot answer</span>
            <span className="ours">
              <img src="/favicon.svg" alt="" width="18" height="18" /> A Crosshold answer
            </span>
          </div>
          {COMPARE.map(({ plain, Icon, ours }) => (
            <div key={plain} className="l-compare-row">
              <p className="plain">{plain}</p>
              <p className="ours">
                <Icon size={22} strokeWidth={2} />
                <span>{ours}</span>
              </p>
            </div>
          ))}
        </Reveal>
      </div>
    </section>
  )
}

/* ---------- questions ---------- */

const REPO = 'https://github.com/Meraj-08/crosshold'

const FAQ: [string, ReactNode][] = [
  [
    'What does Crosshold do?',
    'It reads SEC filings, links the companies, assets and deals they describe, and answers questions that span several companies or years. Every claim cites the filing passage it came from.',
  ],
  [
    'Which companies does it cover?',
    'The filings in two benchmarks. FinMultiHopQA covers ConocoPhillips, Chevron, Disney, Duke Energy, General Motors, NextEra Energy, Southern Co. and ExxonMobil. Fin-RATE covers Valero, Phillips 66, Ralph Lauren, VF Corp. and FIGS.',
  ],
  [
    'Can it invent a citation?',
    'Citations can only point at passages Crosshold retrieved and showed the model. A citation that matches none of them is dropped before you see the answer. The wording can still be wrong, which is why every claim opens its passage.',
  ],
  [
    'How accurate is it?',
    'Fully correct answers are rare on these hard multi-company tests: 14.4% on FinMultiHopQA and 10.3% on Fin-RATE. More than half of Fin-RATE answers are at least partly right. Every number, with its interval, is above.',
  ],
  [
    'How did you keep the benchmark fair?',
    'Questions were held out, and tuning used a separate development split. Every system had the same answer model and passage budget. Answers were shuffled and judged blind. Differences are paired over the same questions, and the losses are published with the wins.',
  ],
  [
    'Why is it slower than plain search?',
    'It narrows the search to the right companies and years and walks the graph before it answers. In the judged run the median answer took about 21 seconds, against 8.5 for plain vector RAG.',
  ],
  [
    'Is it investment advice?',
    'No. Crosshold supports research. It knows only what the filings it has read say, so a missing link is not proof that none exists.',
  ],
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
            What it does, where the filings come from and how we measured it. Something missing?{' '}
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
  ['Method', [['How it works', '#how'], ['Benchmark', '#trust'], ['Every number', '#numbers'], ['Questions', '#faq']]],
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
        <Compare />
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
