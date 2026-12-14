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

**Frozen hybrid configuration (freeze-fmqa-v2, the v1 configuration re-frozen after the review fixes below).** System 4 starts from system 2's ranked list and lets the graph
re-rank it within a bound (a graph-reached passage rises at most five positions) and insert at most one bridge passage,
reached from two or more entities the question names. System 5 is the same with the walk off. The configuration was
chosen on the 90 tuning questions only, on the real extracted graph: equal-weight rank fusion that inserts graph
candidates lost 0.07 to 0.20 Recall@10, while the bounded mode tied with system 2 (Recall@10 −0.002, whole chain
+0.022, neither significant). Those are tuning numbers. The expected test result is a tie with system 2, and it will be
reported as one. Details: `engine/hybrid/README.md`. No retrieval or prompt change after the freeze. The tuning numbers in this paragraph are v1's; v2's are under
"Post-freeze review fixes".

## Post-freeze review fixes

Four bugs were found by code review after `freeze-fmqa-v1` and fixed before any official scoring. The provisional
Stage 1 run made under v1 was discarded unscored. The configuration is re-frozen as `freeze-fmqa-v2`: the hybrid
configuration (`HYBRID` in `engine/hybrid/arms.py`) is unchanged, and there is no other retrieval or prompt change.

1. **Token estimate counted table padding.** `estimate_tokens` was `ceil(characters / 4)` on raw text, so runs of spaces
   in wide tables counted and the shared budget dropped passages that fit (one passage, `CVX_10k_2023.pdf|page_46|chunk_2`,
   126,299 characters as a ranked block: 31,575 estimated tokens before, 1,909 after). The estimate now counts each
   whitespace run as one character. The text sent to the model is unchanged (unedited, padding kept). One estimator for
   every arm's budget, generation's context builder and the supplementary Fin-RATE window budget.
2. **Dense top-k was not the true top-k.** `engine.vector` cut the chunk ranking at `4 × k` before collapsing chunks to
   passages, so passages with many chunks (183 have more than four, up to 13) could crowd out the real top `k`. The
   whole ranking is now walked until `k` passages are found. This covered `search`, `search_filtered`'s dense and BM25
   lists and its backfill.
3. **Year filter missed the label one year earlier.** FinMultiHopQA labels a file by the year in its file name, which is
   not always the fiscal year the text discusses; the two can differ by one in either direction (a 10-K for fiscal year
   Y is usually the Y+1 file; Disney's FY2024 10-K is the 2023 file). A year Y named in a question now targets labels
   Y-1, Y and Y+1, restricted to labels present, in the one shared rule (`engine/graph/entry.py:_years`) behind the graph
   arms' preference and `vector_filtered`'s filter.
4. **Benchmarks view marked the worst error rate as best.** The breakdown and headline tables now mark the lowest value
   as best for error, miss and unretrieved-citation rates (one helper in `frontend/src/views/BenchmarksView.tsx`).

Dev only (the 90 tuning questions), real graph and vector index, `top_k` 10, 6,000-token budget, retrieval-only
scoring by `evaluation/finmultihopqa/score.py`; v1 is the code at `freeze-fmqa-v1`, v2 the code with the fixes:

| Arm | Recall@10 v1 → v2 | Whole chain v1 → v2 | MRR v1 → v2 |
| --- | --- | --- | --- |
| `vector` | 0.378 → 0.385 (+0.007) | 0.167 → 0.156 (-0.011) | 0.429 → 0.433 (+0.004) |
| `vector_filtered` | 0.583 → 0.620 (+0.037) | 0.322 → 0.389 (+0.067) | 0.569 → 0.575 (+0.006) |
| `selfgraph_stock` | 0.339 → 0.344 (+0.005) | 0.111 → 0.111 (+0.000) | 0.447 → 0.449 (+0.002) |
| `hybrid` | 0.581 → 0.619 (+0.038) | 0.344 → 0.411 (+0.067) | 0.564 → 0.574 (+0.010) |
| `hybrid_no_walk` | 0.583 → 0.617 (+0.034) | 0.344 → 0.400 (+0.056) | 0.566 → 0.578 (+0.012) |

Tuning numbers, not results. The v1 row for `vector_filtered` and the hybrid deltas reproduce the freeze evidence
above. The dense `vector` arm's whole-chain figure fell by one question (0.167 → 0.156); attribution on dev puts all
of its change on fix 1 (fix 2 alone left the dense arm unchanged at `k` 50). Nothing was tuned in response.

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
