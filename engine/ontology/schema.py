"""Crosshold graph schema: the spine every filing gets, and the concepts passages mention.

Shared by both benchmarks (Meraj and Kamran). Keep it small; see engine/ontology/README.md.

Spine (built deterministically from corpus metadata, no model):
    Sector <-IN_SECTOR- Company -FILED-> Filing -COVERS_YEAR-> FiscalYear
                                          Filing -CONTAINS-> Passage
    FiscalYear -PRECEDES-> FiscalYear (consecutive years only)

Concepts (extracted from passage prose by a model):
    Passage -MENTIONS-> any concept (added by the pipeline, not by the model)
    Company -HAS_SEGMENT-> Segment
    Company | Segment -HOLDS_STAKE_IN-> JointVenture | Company
    Company | Segment -REPORTS_METRIC-> FinancialMetric
    Company -HAS_INSTRUMENT-> FinancialInstrument
    Company | Segment -SUBJECT_TO-> Regulation
    Company | Segment -EXPOSED_TO-> Risk
    Company | Segment | JointVenture -OPERATES_IN-> Place
    Risk | Regulation -AFFECTS-> Company | Segment | FinancialMetric
"""
from __future__ import annotations

from selfgraph import Schema, entity_id

# --- Entity types -------------------------------------------------------------------------

SPINE_TYPES = ("Sector", "Company", "FiscalYear", "Filing", "Passage")

# Types the model may assign. Company is both spine and concept: other companies named in a
# filing (partners, counterparties) are extracted as Company too.
CONCEPT_TYPES = {
    "Company": "A company or corporate group, including partners and counterparties.",
    "Segment": "A reportable business segment or division of one company. Name it with the company, "
    "e.g. 'Chevron Upstream', never just 'Upstream'.",
    "JointVenture": "A joint venture, affiliate, equity-method investee or project in which companies hold "
    "stakes, e.g. 'Chevron Phillips Chemical', 'Tengizchevroil'.",
    "FinancialMetric": "A financial or operating measure, named generically so it is shared across companies, "
    "e.g. 'Capital expenditures', 'Net income', 'Proved reserves'. Never a number.",
    "FinancialInstrument": "A debt, equity, derivative or financing instrument or facility, e.g. "
    "'Commercial paper', 'Revolving credit facility', 'Interest rate swaps'.",
    "Regulation": "A law, rule, regulatory program or regulator decision, e.g. 'Inflation Reduction Act', "
    "'EPA methane rule'.",
    "Risk": "A named risk or uncertainty the filing discusses, named generically, e.g. 'Commodity price "
    "volatility', 'Wildfire liability'.",
    "Place": "A country, state, region, basin or site, e.g. 'Permian Basin', 'Qatar', 'Florida'.",
}

SPINE_DESCRIPTIONS = {
    "Sector": "GICS sector of a company.",
    "Company": CONCEPT_TYPES["Company"],
    "FiscalYear": "A fiscal year label, named FY2024. Uses the benchmark's year label as given.",
    "Filing": "One 10-K filing of one company for one fiscal year, named 'CVX 10-K FY2023'.",
    "Passage": "One benchmark passage, named by its benchmark passage_id.",
}

# --- Relation types -----------------------------------------------------------------------

# (type, from types, to types, description). The pipeline writes SPINE and MENTIONS itself.
SPINE_RELATIONS = [
    ("IN_SECTOR", ["Company"], ["Sector"], "Company belongs to a sector."),
    ("FILED", ["Company"], ["Filing"], "Company filed this 10-K."),
    ("COVERS_YEAR", ["Filing"], ["FiscalYear"], "Filing reports this fiscal year label."),
    ("CONTAINS", ["Filing"], ["Passage"], "Filing contains this passage."),
    ("PRECEDES", ["FiscalYear"], ["FiscalYear"], "The fiscal year directly before the next one."),
    ("MENTIONS", ["Passage"], [], "Passage mentions this concept. Added for every extracted entity."),
]

# Relations the model may extract between concepts.
CONCEPT_RELATIONS = [
    ("HAS_SEGMENT", ["Company"], ["Segment"], "Company reports this business segment."),
    ("HOLDS_STAKE_IN", ["Company", "Segment"], ["JointVenture", "Company"], "Company or segment owns an interest or stake in it."),
    ("REPORTS_METRIC", ["Company", "Segment"], ["FinancialMetric"], "Company or segment reports this measure."),
    ("HAS_INSTRUMENT", ["Company"], ["FinancialInstrument"], "Company issued, holds or uses this instrument."),
    ("SUBJECT_TO", ["Company", "Segment"], ["Regulation"], "Company or segment is subject to or affected by this regulation."),
    ("EXPOSED_TO", ["Company", "Segment"], ["Risk"], "Company or segment is exposed to this risk."),
    ("OPERATES_IN", ["Company", "Segment", "JointVenture"], ["Place"], "Operates or holds assets in this place."),
    ("AFFECTS", ["Risk", "Regulation"], ["Company", "Segment", "FinancialMetric"], "The risk or rule affects it."),
]
CONCEPT_RELATION_TYPES = tuple(r[0] for r in CONCEPT_RELATIONS)


def _relations(rows):
    return [
        {"type": t, "from": {"types": f}, "to": {"types": to}, "description": d} for t, f, to, d in rows
    ]


SCHEMA = Schema.model_validate(
    {
        "name": "crosshold",
        "version": "0.2",
        "entities": [{"name": n, "description": d} for n, d in SPINE_DESCRIPTIONS.items()]
        + [{"name": n, "description": d} for n, d in CONCEPT_TYPES.items() if n != "Company"],
        "relations": _relations(SPINE_RELATIONS) + _relations(CONCEPT_RELATIONS),
    }
)

# --- Companies ----------------------------------------------------------------------------

# Public reference data (GICS sector, common and legal names), not benchmark data. A ticker
# missing here gets no sector and is named by its ticker: unknown values are never guessed.
COMPANIES = {
    "COP": ("ConocoPhillips", "Energy", ["ConocoPhillips Company"]),
    "CVX": ("Chevron", "Energy", ["Chevron Corporation", "Chevron U.S.A. Inc."]),
    "XOM": ("ExxonMobil", "Energy", ["Exxon Mobil Corporation", "Exxon Mobil", "Exxon"]),
    "DUK": ("Duke Energy", "Utilities", ["Duke Energy Corporation"]),
    "NEE": ("NextEra Energy", "Utilities", ["NextEra Energy, Inc.", "NextEra"]),
    "SO": ("Southern Company", "Utilities", ["The Southern Company", "Southern Co."]),
    "DIS": ("Disney", "Communication Services", ["The Walt Disney Company", "Walt Disney", "Disney"]),
    "GM": ("General Motors", "Consumer Discretionary", ["General Motors Company", "GM"]),
}


def company_name(ticker: str) -> str:
    return COMPANIES[ticker][0] if ticker in COMPANIES else ticker


def company_aliases(ticker: str) -> list[str]:
    if ticker not in COMPANIES:
        return []
    name, _, aliases = COMPANIES[ticker]
    return [a for a in dict.fromkeys([ticker, *aliases]) if a.lower() != name.lower()]


def sector_of(ticker: str) -> str | None:
    return COMPANIES[ticker][1] if ticker in COMPANIES else None


def fiscal_year_name(fiscal_year: int) -> str:
    """FY2024, never 2024. The label is the benchmark's, used as given (see README)."""
    return f"FY{int(fiscal_year)}"


def filing_name(ticker: str, fiscal_year: int | None, form: str = "10-K", *, filing_date: str | None = None) -> str:
    """'CVX 10-K FY2023'; without a fiscal year (Fin-RATE), 'VLO 10-K filed 2025-02-26'."""
    if fiscal_year is None:
        if not filing_date:
            raise ValueError("a filing needs a fiscal year or a filing date")
        return f"{ticker} {form} filed {filing_date}"
    return f"{ticker} {form} {fiscal_year_name(fiscal_year)}"


def company_id(ticker: str) -> str:
    return entity_id("Company", company_name(ticker))


def passage_entity_id(passage_id: str) -> str:
    return entity_id("Passage", passage_id)


def canonical_company(name: str) -> str | None:
    """Map a company name or alias as written in text to the canonical spine name, if it is one of ours."""
    key = " ".join(name.lower().replace(",", " ").split())
    for ticker, (canon, _, aliases) in COMPANIES.items():
        for variant in (canon, ticker, *aliases):
            if key == " ".join(variant.lower().replace(",", " ").split()):
                return canon
    # Fall back on SelfGraph's id rule, which drops The and suffixes such as Inc and Corporation.
    derived = entity_id("Company", name)
    for ticker in COMPANIES:
        if derived == company_id(ticker):
            return company_name(ticker)
    return None
