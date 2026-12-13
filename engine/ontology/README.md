# Ontology (shared: Meraj and Kamran)

**Status: draft 0.2, needs Kamran's agreement before the full ingestion.** The code is
`schema.py`; this page is the version to review.

The graph has two layers. The **spine** comes from corpus metadata with no model call, so
every passage is reachable by company and year even when extraction finds nothing. The
**concepts** come from passage prose, extracted by a model. Tables stay as passage text and
are not extracted (DESIGN, "Graph shape").

## Entity types

| Type | Layer | Named like | Notes |
| --- | --- | --- | --- |
| Sector | spine | `Energy` | GICS sector, from a fixed table in `schema.py` |
| Company | spine + concept | `Chevron` | Our eight companies use one canonical name; aliases cover tickers and legal names. Other companies a filing names are extracted as Company too |
| FiscalYear | spine | `FY2023` | The benchmark's year label as given. It is the file-name year and not always the fiscal period (open decision) |
| Filing | spine | `CVX 10-K FY2023` | One per company and year |
| Passage | spine | the benchmark `passage_id` | Also stored as property and as `external_ids[dataset]` |
| Segment | concept | `Chevron Upstream` | Always prefixed with the company, so segments of different companies never merge by accident |
| JointVenture | concept | `Chevron Phillips Chemical` | Joint ventures, affiliates, equity investees, stake-holding projects |
| FinancialMetric | concept | `Capital expenditures` | Generic, so one metric links companies. Never a number |
| FinancialInstrument | concept | `Commercial paper` | Debt, equity, derivatives, facilities |
| Regulation | concept | `Inflation Reduction Act` | Laws, rules, programmes, regulator decisions |
| Risk | concept | `Commodity price volatility` | Generic, so one risk links companies |
| Place | concept | `Permian Basin` | Countries, states, regions, basins, sites |

## Relations

| Relation | From | To | Written by |
| --- | --- | --- | --- |
| IN_SECTOR | Company | Sector | spine |
| FILED | Company | Filing | spine |
| COVERS_YEAR | Filing | FiscalYear | spine |
| CONTAINS | Filing | Passage | spine |
| PRECEDES | FiscalYear | FiscalYear | spine, consecutive years only |
| MENTIONS | Passage | any concept | pipeline, one per extracted entity (the filing's own company is skipped to avoid a hub) |
| HAS_SEGMENT | Company | Segment | model |
| HOLDS_STAKE_IN | Company, Segment | JointVenture, Company | model |
| REPORTS_METRIC | Company, Segment | FinancialMetric | model |
| HAS_INSTRUMENT | Company | FinancialInstrument | model |
| SUBJECT_TO | Company, Segment | Regulation | model |
| EXPOSED_TO | Company, Segment | Risk | model |
| OPERATES_IN | Company, Segment, JointVenture | Place | model |
| AFFECTS | Risk, Regulation | Company, Segment, FinancialMetric | model |

Segment stakes, regulatory obligations and risks stay attached to the named segment.
A company cannot be inferred to be a segment from ownership alone. Unsupported endpoint
pairs are counted by type in the extraction checks. Unresolved references and merged
duplicates have separate counts.

Each model relation cites its source piece. Matching tolerates OCR spacing, Unicode variants,
HTML entities and alphabetic hyphenation, but the citation is an exact source span. For
REPORTS_METRIC the evidence keeps the whole matching statement, including adjustments,
exclusions and periods. Unverified quotes are counted and leave only a source reference.

## What is deliberately left out

- **Values.** Amounts, percentages and dates stay in the passage text, not in relation
  properties. SelfGraph keys a relation by (from, type, to), so a value from FY2022 and one
  from FY2024 would overwrite each other. The answer model reads values from the cited passages.
- **Event times.** Not set, because the year label is not always the fiscal period. Time comes
  from the path Passage → Filing → FiscalYear.
- **Tables.** Not sent to the model. Table-only passages still get a Passage node on the spine.

## Questions for Kamran

1. Do the Fin-RATE filings fit this spine (a Filing per company and period)? Fin-RATE separates
   the financial period from the publication date; a `published` property on Filing would cover it.
2. Is a GICS sector table acceptable for Fin-RATE's companies, or should Sector come from the dataset?
3. Any concept type Fin-RATE questions need that is missing (for example Person for executives)?
