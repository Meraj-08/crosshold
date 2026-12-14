"""Entry nodes from the question text alone: companies, fiscal years, concepts. No model call.

The lexicon is the graph's own entity names and aliases (EntityCatalog, read once from the store)
plus the company table in engine/ontology/schema.py.

- Companies: our companies by canonical name, alias, or ticker (tickers case-sensitive, so "SO"
  matches but "so" does not). These are the *anchor* companies used for metadata preference.
  Other Company entities (subsidiaries, partners) are matched like concepts.
- Concepts: every non-spine entity is scored by idf-weighted token overlap with the question:
      coverage = idf(name tokens in question) / idf(all name tokens)
      score    = idf(name tokens in question) * coverage
  An entity is an entry if coverage >= MIN_COVERAGE and the matched idf >= MIN_IDF. The best
  MAX_CONCEPTS by (score, id) are kept, and scores are scaled so the best is 1.
- Years: 4-digit years in the question (a range "2022 through 2024" includes 2023). The benchmark's
  year label is the year in the file name, not the fiscal year the text discusses, and the two can
  differ by one in either direction: a 10-K for fiscal year Y is usually filed, and labelled, Y+1,
  but some files carry a label one year before the fiscal year they cover (Disney's FY2024 10-K is
  the 2023-labelled file). So year Y targets labels FY Y-1, FY Y and FY Y+1, restricted to labels
  present. Years are a soft preference here, never a filter.
- Intents: keywords in the question that point at relation types (stake -> HOLDS_STAKE_IN, ...),
  used to order walk expansions.

Option not taken (needs a model call): ask a model to name the entities and relation types in the
question and map them to catalog ids. Same interface; it would replace `find_entry_nodes`.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

from engine.ontology.schema import COMPANIES, SPINE_TYPES, company_id

MIN_COVERAGE = 0.75
MIN_IDF = 2.5
MAX_CONCEPTS = 12

STOPWORDS = frozenset(
    """a an and are as at be by did do does for from has have how in into is it its of on or over that the
    their them these this those through to was were what when which while with within between across each
    both about after before during per than then they also other any all more most such company companies
    s inc llc corp corporation co ltd plc lp""".split()
)

INTENT_WORDS = {
    "HOLDS_STAKE_IN": "stake stakes ownership own owns owned interest interests equity investment investee "
    "affiliate affiliates joint venture ventures jv partner partners partnership",
    "HAS_SEGMENT": "segment segments division divisions",
    "REPORTS_METRIC": "revenue revenues income earnings expense expenses cost costs capital expenditure "
    "expenditures production reserves cash margin ebit depreciation price prices realization volume volumes",
    "HAS_INSTRUMENT": "debt note notes bond bonds credit facility derivative derivatives swap swaps hedge hedges "
    "hedging loan loans guarantee guarantees securities paper collateral",
    "SUBJECT_TO": "regulation regulations regulatory act law laws rule rules compliance epa ferc commission",
    "EXPOSED_TO": "risk risks exposure exposed volatility uncertainty weather competition",
    "OPERATES_IN": "operate operates operating region regions basin basins country countries geographic international domestic field "
    "fields plant plants site sites operations",
    "AFFECTS": "impact impacts affect affects affected influence influenced effect effects",
}

_TOKEN = re.compile(r"[a-z0-9]+")
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")


def _singular(tok: str) -> str:
    if len(tok) > 3 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def tokens(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("'s ", " ")
    return [_singular(t) for t in _TOKEN.findall(text)]


_INTENT_INDEX = {_singular(w): t for t, words in INTENT_WORDS.items() for w in words.split()}


def content_tokens(text: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokens(text) if t not in STOPWORDS))


@dataclass(frozen=True)
class CatalogEntity:
    id: str
    type: str
    name: str
    aliases: tuple[str, ...] = ()


@dataclass
class EntityCatalog:
    """Non-passage entities of one namespace, with a token index and idf over their names."""

    entities: dict[str, CatalogEntity]
    _index: dict[str, set[str]] = field(default_factory=dict, repr=False)
    _names: dict[str, list[list[str]]] = field(default_factory=dict, repr=False)
    _idf: dict[str, float] = field(default_factory=dict, repr=False)
    fiscal_years: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        df: dict[str, int] = defaultdict(int)
        for e in self.entities.values():
            if e.type == "FiscalYear":
                m = re.search(r"(\d{4})", e.name)
                if m:
                    self.fiscal_years.add(int(m.group(1)))
            if e.type in SPINE_TYPES and e.type != "Company":
                continue
            variants = [toks for toks in (content_tokens(n) for n in (e.name, *e.aliases)) if toks]
            if not variants:
                continue
            self._names[e.id] = variants
            for tok in set(t for v in variants for t in v):
                df[tok] += 1
                self._index.setdefault(tok, set()).add(e.id)
        n = max(len(self._names), 1)
        self._idf = {t: math.log(1 + n / c) for t, c in df.items()}

    def idf(self, tok: str) -> float:
        return self._idf.get(tok, 0.0)

    def candidates(self, question_tokens: set[str]) -> set[str]:
        out: set[str] = set()
        for tok in question_tokens:
            out |= self._index.get(tok, set())
        return out

    def name_variants(self, eid: str) -> list[list[str]]:
        return self._names.get(eid, [])


@dataclass
class EntryNodes:
    anchors: list[str] = field(default_factory=list)  # our companies' entity ids
    anchor_tickers: list[str] = field(default_factory=list)
    concepts: dict[str, float] = field(default_factory=dict)  # entity id -> score in (0, 1]
    years: list[int] = field(default_factory=list)  # years named in the question
    year_labels: list[int] = field(default_factory=list)  # fiscal-year labels they target
    intents: list[str] = field(default_factory=list)  # relation types the question points at

    @property
    def ids(self) -> list[str]:
        return sorted(set(self.anchors) | set(self.concepts))

    def weight(self, eid: str) -> float:
        return 1.0 if eid in self.anchors else self.concepts.get(eid, 0.0)


def _anchor_companies(question: str) -> list[str]:
    low = " " + " ".join(tokens(question)) + " "
    found = []
    for ticker, (name, _sector, aliases) in COMPANIES.items():
        names = [name, *aliases]
        hit = re.search(rf"\b{re.escape(ticker)}\b", question) is not None
        hit = hit or any(f" {' '.join(tokens(n))} " in low for n in names if len(n) > 3)
        if hit:
            found.append(ticker)
    return sorted(found)


def _years(question: str, known: set[int]) -> tuple[list[int], list[int]]:
    years = sorted({int(y) for y in _YEAR.findall(question)})
    if len(years) >= 2 and years[-1] - years[0] <= 5:
        years = list(range(years[0], years[-1] + 1))
    labels = sorted({y for year in years for y in (year - 1, year, year + 1) if not known or y in known})
    return years, labels


def find_entry_nodes(question: str, catalog: EntityCatalog) -> EntryNodes:
    q_tokens = set(content_tokens(question))
    tickers = _anchor_companies(question)
    anchors = [company_id(t) for t in tickers if company_id(t) in catalog.entities]
    scored: list[tuple[float, str]] = []
    for eid in sorted(catalog.candidates(q_tokens)):
        if eid in anchors:
            continue
        best = 0.0
        for variant in catalog.name_variants(eid):
            total = sum(catalog.idf(t) for t in variant)
            matched = sum(catalog.idf(t) for t in variant if t in q_tokens)
            if total <= 0 or matched < MIN_IDF:
                continue
            coverage = matched / total
            if coverage >= MIN_COVERAGE:
                best = max(best, matched * coverage)
        if best > 0:
            scored.append((best, eid))
    scored.sort(key=lambda s: (-s[0], s[1]))
    top = scored[:MAX_CONCEPTS]
    peak = top[0][0] if top else 1.0
    years, labels = _years(question, catalog.fiscal_years)
    intents = sorted({_INTENT_INDEX[t] for t in tokens(question) if t in _INTENT_INDEX})
    return EntryNodes(
        anchors=anchors,
        anchor_tickers=tickers,
        concepts={eid: round(s / peak, 6) for s, eid in top},
        years=years,
        year_labels=labels,
        intents=intents,
    )


async def load_catalog(graph, page_size: int = 500) -> EntityCatalog:
    """Every entity except Passage nodes, read through SelfGraph (works on any store)."""
    from engine.ontology.schema import CONCEPT_TYPES

    entities: dict[str, CatalogEntity] = {}
    for type_ in sorted({*SPINE_TYPES, *CONCEPT_TYPES} - {"Passage"}):
        cursor = None
        while True:
            page = await graph.entities.list(type=type_, limit=page_size, cursor=cursor)
            for e in page.items:
                entities[e.id] = CatalogEntity(e.id, e.type, e.name, tuple(e.aliases))
            cursor = getattr(page, "next_cursor", None)
            if not cursor:
                break
    return EntityCatalog(entities)
