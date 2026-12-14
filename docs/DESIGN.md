# Design and evaluation protocol

Written 13 December 2026, before any model run. Nothing here is a result.

## Claim under test

Graph retrieval combined with vector search retrieves more of the required evidence than
vector search with a company and year filter, on questions that span companies or need three hops.
On questions that name their linking concept outright, a tie is expected and will be reported as a tie.

## Frozen slice

Produced by `datasets/finmultihopqa/freeze_slice.py` with seed 20261213. Checksums are in `datasets/finmultihopqa/frozen/manifest.json`.

| Item | Value |
| --- | --- |
| Source | FinMultiHopQA official test split, 15,600 questions |
| Companies | COP, CVX, DIS, DUK, GM, NEE, SO, XOM |
| Company rule | The eight tickers that maximise the number of questions whose every gold passage comes from a chosen company |
| Answerable questions | 2,038 |
| Tuning set | 90 (5 per group), never reported |
| Reported set | 1,948 (everything except the tuning set) |
| Balanced judged subset | 360 (20 per group) |
| Groups | 18: question type x hop count x topology |
| Corpus | 2,143 passages from 24 filings |

Known limits of this slice:

- The corpus holds the benchmark's gold passages for these companies, not whole filings, so retrieval is easier than on full reports.
- Six of the eight companies are energy or utility companies. Results are reported by sector as well as by question type.
- Of the answerable questions, 532 span companies, 856 span years of one company, and 650 sit within one filing.

The engine adds the same header line (`[Company | Fiscal year | Form 10-K]`) to every passage for every system.
The systems see only the question text. Gold answers, reasoning steps, graph patterns and hop
relations never enter the corpus, the graph or any prompt except the judge's.

## Systems compared

All use the same passages, answer model, prompt and passage budget.

1. Dense vector search, the required baseline.
2. Dense plus keyword search with a company and year filter and a reranker, the strongest fair baseline.
3. SelfGraph retrieval as shipped.
4. Graph retrieval on HydraDB plus vector search (the main system).
5. System 4 with the graph walk switched off (control).

**Frozen hybrid configuration (freeze-fmqa-v1).** System 4 starts from system 2's ranked list and lets the graph
re-rank it within a bound (a graph-reached passage rises at most five positions) and insert at most one bridge passage,
reached from two or more entities the question names. System 5 is the same with the walk off. The configuration was
chosen on the 90 tuning questions only, on the real extracted graph: equal-weight rank fusion that inserts graph
candidates lost 0.07 to 0.20 Recall@10, while the bounded mode tied with system 2 (Recall@10 −0.002, whole chain
+0.022, neither significant). Those are tuning numbers. The expected test result is a tie with system 2, and it will be
reported as one. Details: `engine/hybrid/README.md`. No retrieval or prompt change after the freeze.

## Measures

- Recall@10 and MRR against gold passage ids, and the share of questions with the whole evidence chain retrieved.
- Retrieval errors by type: wrong company, wrong fiscal year, missing evidence, incomplete chain.
- Answer label (Correct, Partial, Incorrect) and a 0 to 10 score from a judge model of a different family, blind to the system.
- Dollars, tokens and seconds per question, with and without the graph build spread across questions.
- Every figure by question type, hop count and sector, with 95% confidence intervals and paired tests.

## Rules

- Tuning uses the 90 tuning questions only.
- The reported set is run once per system.
- `make eval` reruns from cached model calls. `make eval-fresh` reruns without the cache.
- Files under `datasets/<dataset>/frozen/` do not change after the first run.
- The same protocol applies to Fin-RATE once its slice is frozen. FinMultiHopQA is the primary result.

## Graph shape

Spine: Sector, Company, FiscalYear, Filing, Passage. Passages link to the concepts they mention:
financial metrics, joint ventures and stakes, financial instruments, segments, regulations, risks, places.
Year nodes are named `FY2024`, not `2024`. Tables stay as passage text; the graph is built from prose.
