# On SEC filings, a filtered baseline tied our graph RAG. Here is what the graph actually buys you.

Many GraphRAG write-ups compare a graph pipeline against an unfiltered vector baseline that lacks metadata filters, keyword search, or reranking. When we tested [Crosshold](https://crosshold.vercel.app/) on SEC Form 10-K filings, we built the strongest fair control alongside it and pre-registered what we expected.

Crosshold uses [SelfGraph](https://github.com/hydra-db/selfgraph) to turn 10-K prose into entities and relations stored in [HydraDB](https://github.com/hydra-db/hydradb), paired with a dense-plus-BM25 passage index. On the official test split of FinMultiHopQA (Arun et al., [arXiv:2510.02906](https://arxiv.org/abs/2510.02906)), Crosshold's `hybrid` arm beats plain vector search clearly: Recall@10 rises from `0.430` to `0.584` (`+0.155`, 95% CI `[+0.140, +0.169]`, `+36%`), complete evidence chains rise from `0.221` to `0.338` (`+53%`), and fully correct answers rise from `8.6%` to `14.4%` (`1.7×`, `n = 360`).

It also **ties** a well-filtered baseline (`vector_filtered`: Recall@10 `0.588`, complete chains `0.344`, fully correct `14.2%`). Switching the graph walk off (`hybrid_no_walk`) changes nothing measurable (`0.584` Recall@10, `0.336` complete chains, `15.3%` fully correct). On this benchmark, company and fiscal-year scoping drives the retrieval gain—not graph traversal. What the graph gives you instead is the cited cross-company path and the dated filing timeline.

## Setup

We froze a slice of FinMultiHopQA's official 15,600-question test split at tag [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2) (`6193ce5`, protocol in [`DESIGN.md`](DESIGN.md)). The slice covers **8 companies** (`COP`, `CVX`, `DIS`, `DUK`, `GM`, `NEE`, `SO`, `XOM`), **24 filings**, and **2,143 gold passages** split into `5,053` chunks (`BAAI/bge-base-en-v1.5` + BM25). Of `2,038` answerable questions, `90` formed a tuning-only dev set (never reported), `1,948` formed the retrieval split, and `360` (`20` from each of `18` question-type × hop-count × topology groups) formed the balanced judged subset.

Building the graph took a one-off **$14.50** in API spend (`1,385` `claude-sonnet-5-5` calls, `4.07M` input + `0.64M` output tokens, `43` minutes wall time) for **4,328 nodes and 12,299 edges** in HydraDB, then replayed onto local Kuzu at `$0` for the scored runs. Every arm shares the same passages, top-10 cutoff, estimated `6,000`-token context budget, answer prompt, and answer model (`claude-sonnet-5-5` via `claude -p`). Answers were graded by a single unofficial judge (`gpt-5.6-luna` via Codex, prompt SHA-256 `522dfc30…`, seed `20261213`).

| Arm | What goes into context | Design role |
| --- | --- | --- |
| `vector` | Dense top-10 passages (`BAAI/bge-base-en-v1.5`, no company/year filter, no BM25, no reranker) | Required baseline |
| `vector_filtered` | Dense + BM25 scoped to the question's companies and years (`{Y-1, Y, Y+1}`), reranked | Fair control |
| `selfgraph_stock` | SelfGraph 0.3.0 default retrieval (`bfs`, depth 3, 20 BM25 seeds, no rerank) | Stock graph baseline |
| `hybrid` | `vector_filtered`'s list re-ranked by HydraDB graph walk (up to `+5` positions, at most `1` bridge passage inserted) | Main Crosshold system |
| `hybrid_no_walk` | Identical to `hybrid` with `walk=False` | No-graph ablation |

## Results: beats plain vector, ties the filtered baseline

Across all `1,948` retrieval questions and `360` judged questions, `hybrid`, `hybrid_no_walk`, and `vector_filtered` form a dead heat, well ahead of `vector` and `selfgraph_stock`:

| Arm | Recall@10 (`1,948`) | Complete chain@10 (`1,948`) | MRR@10 (`1,948`) | Fully correct (`360`) | Mean score / 10 (`360`) | List $ / answer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `vector` | 0.430 [0.413, 0.447] | 0.221 [0.203, 0.240] | 0.405 [0.387, 0.423] | 8.6% [6.1, 12.0] | 3.60 [3.27, 3.93] | $0.0295 |
| `selfgraph_stock` | 0.353 [0.338, 0.369] | 0.134 [0.120, 0.150] | 0.445 [0.426, 0.465] | 8.6% [6.1, 12.0] | 3.47 [3.14, 3.80] | $0.0247 |
| `vector_filtered` | **0.588** [0.572, 0.604] | **0.344** [0.323, 0.365] | **0.578** [0.560, 0.596] | 14.2% [10.9, 18.1] | 4.45 [4.12, 4.78] | $0.0303 |
| `hybrid` | 0.584 [0.568, 0.600] | 0.338 [0.318, 0.360] | 0.550 [0.532, 0.567] | 14.4% [11.2, 18.5] | 4.44 [4.10, 4.77] | $0.0303 |
| `hybrid_no_walk` | 0.584 [0.568, 0.600] | 0.336 [0.316, 0.358] | 0.552 [0.534, 0.570] | **15.3%** [11.9, 19.4] | **4.47** [4.13, 4.81] | $0.0300 |

Paired differences (bootstrap 95% intervals, `2,000` resamples, seed `20261213`; full tables in [`results/finmultihopqa/README.md`](../results/finmultihopqa/README.md)):

- **`hybrid` vs `vector`:** `+0.155` Recall@10 `[+0.140, +0.169]` (`+36%`), `+0.117` complete chains `[+0.099, +0.135]` (`+53%`), `+0.145` MRR `[+0.127, +0.163]`, and `+5.8` percentage points fully correct `[+2.8, +8.9]`, `p < 0.001` (`+0.84` mean score `[+0.57, +1.11]`). Questions where retrieval found zero gold passages dropped from `617` (`vector`) to `298` (`hybrid`) out of `1,948` (`294` for `vector_filtered`).
- **`hybrid` vs `vector_filtered`:** `−0.003` Recall@10 `[−0.008, +0.002]` (`p = 0.20`), `−0.006` complete chains `[−0.013, +0.002]` (`p = 0.15`), `+0.3` percentage points fully correct `[−2.2, +2.8]` (`p = 0.83`). A tie on every retrieval and answer score except MRR, where `vector_filtered` ranks the first relevant hit higher (`0.578` vs `0.550`, `−0.028`, `p < 1e−8`).
- **`hybrid` vs `hybrid_no_walk`:** `+0.001` Recall@10 (`p = 0.69`), `+0.002` complete chains (`p = 0.39`), `−0.8` percentage points fully correct (`p = 0.61`). The graph walk contributes no measurable retrieval lift.

![Grouped bar charts of FinMultiHopQA Recall@10 on 1,948 questions and fully correct answers on 360 questions across Cross-company, Cross-year, Within-filing, and All questions for vector, vector_filtered, and hybrid](img/x-article-by-type.svg)

*Figure 1: Recall@10 (`n = 1,948`) and fully correct answers (`n = 360`) by question topology. Filtering drives the jump over plain `vector` in every subgroup, while `hybrid` and `vector_filtered` track each other tightly and cross-company answers stay near 3–4%. Source: [`results/finmultihopqa/analysis_v2.md`](../results/finmultihopqa/analysis_v2.md) and [`scores_v2_test_judged.json`](../results/finmultihopqa/scores_v2_test_judged.json).*

| Subgroup | `n` (`1,948` / `360`) | Recall@10 `vector` | Recall@10 `filtered` | Recall@10 **`hybrid`** | Fully correct `vector` | Fully correct `filtered` | Fully correct **`hybrid`** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2-hop | 562 / 120 | 0.462 | 0.634 | 0.631 | 12.5% | 23.3% | 22.5% |
| 3-hop | 1,386 / 240 | 0.417 | 0.569 | 0.566 | 6.7% | 9.6% | 10.4% |
| Cross-company | 502 / 120 | 0.276 | 0.401 | 0.405 | 3.3% | 4.2% | 3.3% |
| Cross-year | 826 / 120 | 0.486 | 0.647 | 0.641 | 7.5% | 14.2% | 15.0% |
| Within one filing | 620 / 120 | 0.480 | 0.660 | 0.654 | 15.0% | 24.2% | 25.0% |
| Qualitative | 880 / 180 | 0.489 | 0.626 | 0.627 | 8.9% | 12.8% | 14.4% |
| Quantitative | 1,068 / 180 | 0.381 | 0.556 | 0.550 | 8.3% | 15.6% | 14.4% |

Every arm struggles on **cross-company synthesis**: even when `hybrid` and `vector_filtered` raise cross-company complete chains from `7.0%` (`vector`) to `17.7%` and `17.1%` (`n = 502`), only `3.3–5.8%` of cross-company test answers (`n = 120`) score `10/10` across all five systems.

### Supplementary check on Fin-RATE

On Fin-RATE (Jiang et al., [arXiv:2602.07294](https://arxiv.org/abs/2602.07294)), which has no designated official test split, we evaluated `747` held-out questions across `5` companies (`VLO`, `PSX`, `RL`, `VFC`, `FIGS`; [`results/finrate/README.md`](../results/finrate/README.md)). `hybrid` reached `0.499` Recall@10 vs `0.337` for `vector` (`12.4%` vs `9.0%` under our unofficial Opus 5.5 judge; `10.3%` vs `6.8%` under the paper's judge prompt). An important disclosure: Crosshold's company and year filter did **not** fire on Fin-RATE because those five companies are absent from `engine/ontology/schema.py`'s `COMPANIES` list and Fin-RATE lacks fiscal-year labels, so `vector_filtered` (`0.506` Recall@10) and `hybrid`'s base list ran BM25 + dense + reranker without filtering.

Rebuilding the Fin-RATE paper's own pipelines on the same corpus showed that retrieval is tied (`66.8%` gold in top 10 for the paper's `BM25+R` vs `65.1%` for `hybrid` and `65.3%` for `vector_filtered`), yet the paper's pipelines score much higher on end-to-end accuracy (`20.6%` for `VF+R` at `51,141` input tokens and `$0.109`/answer; `31.0%` for `BM25+R` on a 200-question sample at `153,659` input tokens and `$0.316`/answer, vs our `10.3%` at `8,321` input tokens and `$0.023`/answer)—because they hand the model five whole sections instead of a `6,000`-token window (`~5×` and `~14×` our cost per answer). A cross-family check on `100` questions between Claude Opus 5.5 and OpenAI `gpt-5.6-luna` ranked all five arms in the exact same order with `96%` agreement on correctness (`κ = 0.821`).

## One concrete worked example with evidence

Benchmark scores measure whether the right passage reached the top 10. A buy-side or credit analyst covering a watchlist asks a harder operational question: *"Which other companies on my watchlist is Chevron tied to by contract or ownership, and where does each filing say so?"*

Here is what the Crosshold graph surfaces around **Chevron** from peer filings in the frozen slice—each link carrying its exact 10-K passage and filing metadata (available to explore in the [live Research view](https://crosshold.vercel.app/#/ask)):

1. **Customer supply contract (Southern Company → Chevron):** Southern Company's FY2023 Form 10-K, filed `2024-02-15` (SEC EDGAR accession `0000092122-24-000009`, passage `SO_10k_2023.pdf|page_115|chunk_3`), discloses that Mississippi Power and its largest retail customer, Chevron Products Company, have agreements under which Mississippi Power provides retail electric service to Chevron's Pascagoula, Mississippi refinery through at least `2038` (granting Chevron a security interest in Mississippi Power's co-generation assets at the refinery). Chevron's own FY2024 10-K (`CVX_10k_2024.pdf|page_18|chunk_1`) separately identifies the Pascagoula Refinery in its U.S. Gulf Coast operations.
2. **Joint venture ownership (ConocoPhillips ↔ Chevron):** ConocoPhillips's FY2024 Form 10-K, filed `2025-02-18` (accession `0001163165-25-000012`, passage `COP_10k_2024.pdf|page_12|chunk_5`), reports a `52.2%` equity-method interest in Alba Plant LLC in Equatorial Guinea alongside Chevron Corporation (`27.8%`) and SONAGAS (`20.0%`), plus `45.0%` each with Chevron in Atlantic Methanol Production Company LLC (`AMPCO`, `10.0%` SONAGAS). Chevron's FY2024 10-K (`CVX_10k_2024.pdf|page_14|chunk_1`) corroborates both sides: a `32%` nonoperated interest in the Alba gas and condensate field, `28%` in the Alba LPG Plant, and `45%` in AMPCO. (A third watchlist link in the live demo traces arbitration over ExxonMobil's right of first refusal at Guyana's Stabroek Block delaying Chevron's Hess acquisition, `CVX_10k_2024.pdf|page_104|chunk_3`, filed `2025-02-21`; post-filing deal closure is outside the corpus.)

![Diagram of two verified cross-company graph paths around Chevron: Southern Company's Mississippi Power supplying Chevron's Pascagoula refinery through 2038 (SO_10k_2023.pdf|page_115|chunk_3), and ConocoPhillips's 52.2% / 27.8% / 20.0% Alba Plant LLC joint venture with Chevron and SONAGAS (COP_10k_2024.pdf|page_12|chunk_5), contrasted with keyword false positives like COP 21](img/x-article-chevron-paths.svg)

*Figure 2: Verified cross-company graph paths anchored to exact SEC 10-K passages around Chevron. Terms like "refinery" and "natural gas" match every oil major in a flat vector store, while naive ticker matching hits false friends such as Exxon's "COP 21" climate-conference reference (`XOM_10k_2022.pdf|page_56|chunk_1`). Source: frozen corpus passages cited above, [`README.md`](../README.md#what-only-the-graph-shows), and [`GTM.md`](GTM.md).*

## Latency tradeoff

That extra graph structure comes with a real latency cost. In our fair single-arm retrieval pass (seeded sample under a 4-thread cap for Kuzu and onnxruntime, `3` untimed warm-ups, empty cache, recorded in [`results/finmultihopqa/latency_v2.json`](../results/finmultihopqa/latency_v2.json)):

| Arm | Sample `n` | p50 retrieval | p90 retrieval | p95 retrieval | Recall@10 (`1,948`) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `vector` | 150 | **29 ms** | 36 ms | 38 ms | 0.430 |
| `vector_filtered` | 150 | 1.86 s | 2.26 s | 2.45 s | **0.588** |
| `hybrid_no_walk` | 100 | 3.99 s | 4.78 s | 5.23 s | 0.584 |
| `hybrid` | 100 | 4.59 s | 6.01 s | 6.45 s | 0.584 |
| `selfgraph_stock` | 50 | 9.18 s | 10.98 s | 11.32 s | 0.353 |

![Scatter and whisker chart plotting retrieval latency p50 and p95 in seconds against Recall@10 across all five arms, showing vector_filtered at 1.86 s and 0.588 vs hybrid at 4.59 s and 0.584 with a +0.60 s p50 graph walk overhead](img/x-article-latency-tradeoff.svg)

*Figure 3: Retrieval latency (`p50` dot, `p95` whisker) vs. Recall@10 across all five arms. `vector_filtered` sits at the retrieval Pareto frontier (`1.86 s` p50, `0.588` Recall@10). `hybrid` takes `4.59 s` (`2.5×` slower) for tied recall; subtracting `hybrid_no_walk` (`3.99 s`) isolates `+0.60 s` at p50 (`+1.22 s` at p95) for the graph walk itself, with the remainder spent on entry-node matching and graph queries. Source: [`results/finmultihopqa/latency_v2.json`](../results/finmultihopqa/latency_v2.json) and [`scores_v2_retrieval.json`](../results/finmultihopqa/scores_v2_retrieval.json).*

Two measurement disclosures apply to latency: `hybrid_no_walk` was measured on its fourth attempt after three earlier runs exceeded the machine-load limit of `8` (`results/finmultihopqa/README.md#latency`), and the answer-generation logs (`latency_v2.json` section `b`) mix cached retrievals with synchronous event-loop stalls across batches of 5 (`vector` gives the cleanest generation baseline at `8.1 s` p50 via `claude -p`).

## Challenges and what broke along the way

1. **Unscoped reciprocal rank fusion lost to the filtered baseline.** On the `90` tuning questions (`make hybrid-grid`, [`engine/hybrid/README.md`](../engine/hybrid/README.md)), inserting graph candidates into an unscoped dense list by RRF lost `0.074` Recall@10 at `graph_k=5` and `0.204` at `graph_k=50` because graph hits displaced stronger passages. Replacing RRF with bounded `bridge-insert` over `vector_filtered`'s list (a graph-reached passage rises at most `5` positions, plus at most `1` bridge passage) eliminated the regression—and we documented in [`DESIGN.md`](DESIGN.md) before the test run that we expected a tie.
2. **Benchmark filenames encode filing year, not fiscal year—and 16 pairs are duplicates.** Auditing FinMultiHopQA's source filings against SEC EDGAR showed that for all seven December-year-end companies in our slice (`COP`, `CVX`, `DUK`, `GM`, `NEE`, `SO`, `XOM`), `<TICKER>_10k_2022.pdf` is actually the **FY2021** 10-K; across the full `96`-company Parquet, `64` of `83` `*_10k_2022.pdf` files are FY2021. Worse, `DIS_10k_2023.pdf` and `DIS_10k_2024.pdf` are both extracts of Disney's **FY2024** 10-K (filed `2024-11-14`, accession `0001744489-24-000276`), while Disney's actual FY2023 10-K (filed `2023-11-21`, accession `0001744489-23-000216`—the first 10-K containing `"three segments: Entertainment"`) is absent from the slice (`16` companies in the full Parquet duplicate their FY2024 filing under both `_2023.pdf` and `_2024.pdf`). That forced two changes: widening Crosshold's shared year rule to target `{Y-1, Y, Y+1}` (`engine/graph/entry.py:_years`) and displaying SEC filing dates in the [Filing history](https://crosshold.vercel.app/#/history) UI so recast numbers are never confused with original disclosures.

![Timeline of Disney Form 10-K filings from November 2022 to November 2024 showing the split from two segments to three segments and how FinMultiHopQA labels both DIS_10k_2023.pdf and DIS_10k_2024.pdf from the November 2024 filing](img/x-article-disney-timeline.svg)

*Figure 4: Disney's segment reorganization across SEC EDGAR filings vs. FinMultiHopQA's filename labels. Successive 10-Ks recast prior years on the new three-segment grid, and `DIS_10k_2023.pdf` is a re-formatted copy of the FY2024 filing rather than the November 2023 10-K. Source: SEC EDGAR CIK `0001744489`, [`GTM.md`](GTM.md), and [`DESIGN.md`](DESIGN.md).*

3. **Pre-freeze review bugs and upstream SelfGraph fixes.** Code review after `freeze-fmqa-v1` caught four bugs before official scoring (the provisional v1 run was discarded unscored; [`DESIGN.md`](DESIGN.md#post-freeze-review-fixes)): `estimate_tokens` counted raw spaces in wide tables (inflating `CVX_10k_2023.pdf|page_46|chunk_2` from `1,909` to `31,575` estimated tokens), `engine.vector` cut chunk rankings at `4 × k` before passage deduplication, the year filter missed `{Y-1}`, and the UI highlighted the highest error rate as best. We also found and reported six bugs upstream in SelfGraph: [#1470](https://github.com/hydra-db/selfgraph/issues/1470) / [PR #1492](https://github.com/hydra-db/selfgraph/pull/1492) (merged), [#1495](https://github.com/hydra-db/selfgraph/issues/1495) / [PR #1504](https://github.com/hydra-db/selfgraph/pull/1504) (merged), [#1547](https://github.com/hydra-db/selfgraph/issues/1547) / [PR #1557](https://github.com/hydra-db/selfgraph/pull/1557) (open), and [#1552](https://github.com/hydra-db/selfgraph/issues/1552), [#1553](https://github.com/hydra-db/selfgraph/issues/1553), [#1572](https://github.com/hydra-db/selfgraph/issues/1572) (approved for PR).

## Limits

- **Gold-passage slice, sector skew.** The FinMultiHopQA corpus contains `2,143` benchmark gold passages rather than full 10-K filings, and `6` of the `8` companies are in energy or utilities.
- **Single unofficial judge.** FinMultiHopQA accuracy uses `gpt-5.6-luna` alone (and Fin-RATE uses Opus 5.5, with the `100`-question OpenAI cross-check), rather than the papers' judge ensembles. Comparisons across arms hold more reliably than absolute percentages.
- **Token-budget estimator caveat.** `estimate_tokens` collapses whitespace runs when packing the `6,000`-token budget, while padded Markdown tables are passed verbatim to the answer model.
- **Cross-company answer ceiling.** Better retrieval did not solve multi-company synthesis: every arm remained at `3.3–5.8%` fully correct on cross-company questions.

## Reproduce

Every FinMultiHopQA number in this article replays offline from the committed per-question rows (`results/finmultihopqa/rows_v2/`, no benchmark text, Python standard library only, ~2.5 minutes on one core):

```bash
git clone https://github.com/Meraj-08/crosshold.git && cd crosshold && make eval
```

A passing run ends with `ALL METRICS MATCH THE PUBLISHED SCORES`.

- **Live demo:** https://crosshold.vercel.app/ ([Research](https://crosshold.vercel.app/#/ask) · [Filing history](https://crosshold.vercel.app/#/history) · [Benchmarks](https://crosshold.vercel.app/#/benchmarks))
- **Results and intervals:** [`results/finmultihopqa/README.md`](../results/finmultihopqa/README.md) · [`results/finrate/README.md`](../results/finrate/README.md)
- **Protocol and harness:** [`docs/DESIGN.md`](DESIGN.md) · [`benchmark/README.md`](../benchmark/README.md) · [`docs/GTM.md`](GTM.md)
