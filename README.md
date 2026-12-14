# Crosshold

**What connects the companies on your watchlist, traced through their SEC filings.**

Ask what links two companies, follow the path through a shared contract, venture or regulation to the cited 10-K passage, and see how successive filings describe the same fiscal period. Built on [HydraDB](https://github.com/hydra-db/hydradb) and [SelfGraph](https://github.com/hydra-db/selfgraph).

**[Open the live demo →](https://crosshold.vercel.app/)**

[![Live demo](https://img.shields.io/badge/demo-live-2ea44f)](https://crosshold.vercel.app/)
[![Benchmark](https://img.shields.io/badge/benchmark-FinMultiHopQA-1f6feb)](https://huggingface.co/datasets/domyn/FinMultiHopQA)
[![Split](https://img.shields.io/badge/split-official%20test%20·%201%2C948%20questions-1f6feb)](results/finmultihopqa/README.md)
[![Frozen](https://img.shields.io/badge/frozen-freeze--fmqa--v2-6e7781)](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2)
[![License](https://img.shields.io/badge/license-MIT-6e7781)](LICENSE)

<!-- TODO(Kamran): add a screenshot or short GIF of the live demo here (Research view following a cross-company path, then Filing history). -->

| | |
| --- | --- |
| **Use it** | https://crosshold.vercel.app/ · [Research](https://crosshold.vercel.app/#/ask) · [Filing history](https://crosshold.vercel.app/#/history) · [Benchmarks](https://crosshold.vercel.app/#/benchmarks) |
| **Headline** | Recall@10 **0.430 → 0.584** and complete evidence chains **0.221 → 0.338** over plain vector RAG, on 1,948 official test questions. Fully correct answers **8.6% → 14.4%** on 360 judged questions. |
| **The catch** | A strong filtered baseline (company and year scoping, keyword search, reranker) **ties** us. Most of the gain is that scoping; the graph walk adds no measurable retrieval value. |
| **Rerun it** | `make eval` recomputes every score from the saved run files, with no model calls ([Reproduce](#reproduce)) |
| **Evidence** | [`results/finmultihopqa/`](results/finmultihopqa/README.md), frozen at tag [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2) (`6193ce5`) |

## Judge it in 90 seconds

1. **See the product.** Open [Research](https://crosshold.vercel.app/#/ask) and ask what connects Chevron to the rest of the watchlist. Every link opens its filing passage. Then open [Filing history](https://crosshold.vercel.app/#/history) for Disney's segments.
2. **Check the numbers.** [Benchmarks](https://crosshold.vercel.app/#/benchmarks) shows every system on every question. The same figures, with intervals and paired tests, are in [`results/finmultihopqa/README.md`](results/finmultihopqa/README.md).
3. **Read the honest result.** The tie with the filtered baseline and the no-gain graph walk are in [Honest findings](#honest-findings). The design doc predicted the tie [before the test](docs/DESIGN.md#systems-compared).
4. **Rerun the scores.** `make eval`, from the saved run manifests and responses ([Reproduce](#reproduce)).
5. **See the buyer.** Persona, pain, pricing hypothesis and pilot plan: [`docs/GTM.md`](docs/GTM.md).

## Results at a glance

FinMultiHopQA official test split, frozen at [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2). Every arm uses the same passages, prompt, answer model (`claude-sonnet-5-5`), top 10 and 6,000-token evidence budget.

### Retrieval · 1,948 questions

| Arm | What it is | Recall@10 | Complete chain@10 | MRR@10 |
| --- | --- | ---: | ---: | ---: |
| `vector` | Dense vector search (required baseline) | 0.430 | 0.221 | 0.405 |
| `vector_filtered` | Dense + keyword, company and year filter, reranker (strongest fair baseline) | **0.588** | **0.344** | **0.578** |
| `selfgraph_stock` | SelfGraph retrieval as shipped | 0.353 | 0.134 | 0.445 |
| `hybrid` | `vector_filtered`'s list, re-ranked by the HydraDB graph (main system) | 0.584 | 0.338 | 0.550 |
| `hybrid_no_walk` | `hybrid` with the graph walk off (control) | 0.584 | 0.336 | 0.552 |

Complete chain = every required passage in the top 10.

```mermaid
xychart-beta
    title "FinMultiHopQA, 1,948 questions: Recall@10 (bars) and complete chain@10 (line)"
    x-axis ["vector", "selfgraph_stock", "hybrid", "hybrid_no_walk", "vector_filtered"]
    y-axis "Score" 0 --> 0.7
    bar [0.430, 0.353, 0.584, 0.584, 0.588]
    line [0.221, 0.134, 0.338, 0.336, 0.344]
```

| `hybrid` compared with | Recall@10 | Complete chain@10 | MRR@10 |
| --- | ---: | ---: | ---: |
| `vector` | **+0.155** [+0.140, +0.169] · **+36%** | **+0.117** [+0.099, +0.135] · **+53%** | +0.145 [+0.127, +0.163] |
| `vector_filtered` | −0.003 [−0.008, +0.002], p = 0.20 · tie | −0.006 [−0.013, +0.002], p = 0.15 · tie | −0.028 [−0.037, −0.019], p < 1e−8 |
| `hybrid_no_walk` | +0.001, p = 0.69 · tie | +0.002, p = 0.39 · tie | −0.003, p = 0.37 · tie |

Paired bootstrap 95% intervals (2,000 resamples, seed `20261213`).

### Answers · 360 judged questions

The 360-question sample takes 20 questions from each of 18 partitions, mirroring the [paper's expert calibration](https://arxiv.org/abs/2510.02906).

| Arm | Fully correct (10/10) | Partial | Incorrect | Mean score / 10 |
| --- | ---: | ---: | ---: | ---: |
| `vector` | 8.6% [6.1, 12.0] | 59.2% | 32.2% | 3.60 |
| `vector_filtered` | 14.2% [10.9, 18.1] | 65.0% | 20.8% | 4.45 |
| `selfgraph_stock` | 8.6% [6.1, 12.0] | 56.4% | 35.0% | 3.47 |
| `hybrid` | 14.4% [11.2, 18.5] | 64.2% | 21.4% | 4.44 |
| `hybrid_no_walk` | **15.3%** [11.9, 19.4] | 64.2% | 20.5% | **4.47** |

- `hybrid` vs `vector`: **+5.8 points** fully correct [+2.8, +8.9], p < 0.001, about **1.7×**. Mean score +0.84.
- `hybrid` vs `vector_filtered`: +0.3 points [−2.2, +2.8], p = 0.83. **Tie.**
- Judge: `gpt-5.6-luna` via Codex, an **unofficial** single judge (the paper uses an ensemble). Same prompt and seed for every arm, so comparisons between arms hold better than absolute numbers.

## What only the graph shows

The benchmark scores retrieval. The product case is the path between companies and the dated record, which a ranked passage list does not show. Three cross-company links in the corpus, each with its filing passage:

| Link | What the filing says |
| --- | --- |
| **Southern Company → Chevron**, customer contract | "Mississippi Power and its largest retail customer, Chevron Products Company (Chevron), have agreements under which Mississippi Power provides retail service to the Chevron refinery in Pascagoula, Mississippi through at least 2038." Southern 10-K filed 2024-02-15 (`SO_10k_2023.pdf\|page_115\|chunk_3`) |
| **ConocoPhillips ↔ Chevron**, joint venture | ConocoPhillips owns 52.2% of Alba Plant LLC, "our joint venture with Chevron Corporation (27.8 percent)". FY2024 10-K filed 2025-02-18 (`COP_10k_2024.pdf\|page_12\|chunk_5`) |
| **Exxon Mobil → Chevron**, contract right over a deal | An arbitration over Exxon's right of first refusal in the Stabroek Block "has delayed completion" of Chevron's Hess acquisition. Chevron FY2024 10-K filed 2025-02-21 (`CVX_10k_2024.pdf\|page_104\|chunk_3`) |

**Disney's segments, filing by filing** ([Filing history](https://crosshold.vercel.app/#/history)):

| Filed | Filing | Segments |
| --- | --- | --- |
| 2022-11-29 | Fiscal 2022 10-K | Two: Disney Media and Entertainment Distribution, and Disney Parks, Experiences and Products |
| 2023-11-21 | Fiscal 2023 10-K | First 10-K whose EDGAR text contains "three segments: Entertainment" (outside the benchmark slice) |
| 2024-11-14 | Fiscal 2024 10-K | Three: Entertainment, Sports and Experiences, with fiscal 2022 reprinted on the new grid |

The benchmark's own file names get this wrong: `DIS_10k_2023.pdf` and `DIS_10k_2024.pdf` are both the fiscal 2024 10-K. Crosshold shows the filing date next to every passage.

## How it works

```mermaid
flowchart LR
    F["24 SEC 10-K filings<br/>8 companies · 2,143 passages"]
    F --> X["SelfGraph extraction<br/>claude-sonnet-5-5<br/>1,385 calls · $14.50"]
    X --> G[("HydraDB graph<br/>4,328 nodes · 12,299 edges")]
    F --> V[("Vector index<br/>bge-base-en-v1.5 + BM25<br/>5,053 chunks")]
    G --> A{"5 retrieval arms<br/>top 10 · 6,000-token budget"}
    V --> A
    A --> L["Answer generation<br/>claude-sonnet-5-5"]
    A --> S["Retrieval scoring<br/>Recall@10 · complete chain · MRR"]
    L --> J["Judge<br/>gpt-5.6-luna (unofficial)"]
```

- **Graph.** SelfGraph extracts entities and relations from each passage and writes them to HydraDB. The scored run replayed the same extraction into Kuzu at $0.
- **Main arm.** `hybrid` takes `vector_filtered`'s ranked list and lets the graph re-rank it within a bound: a graph-reached passage rises at most five places, and at most one bridge passage is inserted, reached from two or more entities the question names ([design](docs/DESIGN.md#systems-compared)).
- **Product.** The [backend](backend/README.md) serves the Research, Filing history and Benchmarks views of the [frontend](frontend/README.md).

## Honest findings

- **The graph walk adds no measurable retrieval value.** `hybrid` and `hybrid_no_walk` tie on every measure (p ≥ 0.37). The design doc predicted a tie with the filtered baseline before testing, and the test confirmed it.
- **Most of the gain is company and year scoping.** `vector_filtered` alone is +0.158 Recall@10 over `vector`; `hybrid` adds nothing significant on top and ranks the first relevant passage slightly lower (MRR −0.028).
- **Cross-company questions are the hardest.** For `hybrid`, complete chains reach 0.177 on cross-company questions against 0.387 cross-year and 0.403 within one filing ([`report_v2_retrieval.txt`](results/finmultihopqa/report_v2_retrieval.txt)).
- **SelfGraph's stock retrieval alone is below plain vector search** on recall and complete chains, though it ranks its first hit higher (MRR 0.445 vs 0.405).
- **The graph's value is inspection**: the path between companies and the dated disclosure record. That is a product claim, not a benchmark result.

## Fin-RATE · supplementary

Fin-RATE has no official test split, so it is reported apart. On 747 held-out questions over 5 companies, keyword fusion and reranking account for the gain over plain `vector`. The company and year filter did not fire here: these five companies are not in the schema's company list, and Fin-RATE has no fiscal-year labels. Retrieval was scored at the parent-section level on local Kuzu. Details: [`results/finrate/README.md`](results/finrate/README.md).

| Arm | Recall@10 | Fully correct (unofficial Opus judge) |
| --- | ---: | ---: |
| `vector_filtered` | 0.506 | 11.9% |
| `hybrid_no_walk` | 0.505 | 12.3% |
| `hybrid` | 0.499 | 12.4% |
| `selfgraph_stock` | 0.341 | 7.8% |
| `vector` | 0.337 | 9.0% |

**Against the Fin-RATE paper's own pipelines,** rebuilt on our corpus and questions with the paper's judge prompt:

- **Our retrieval is ahead of its best end-to-end retriever:** 65% of questions have gold in our top 10 against 36% for its VF+R. Its BM25+R matches ours (+1.5).
- **Its pipelines answer more questions correctly:** 20.6% against our 10.3% (+10.3 points, p ≈ 5e-10). They hand the model 5 whole sections (~51k tokens) where we hand 10 windows within a 6,000-token budget.
- **That costs about 5× more per answer** ($0.109 against $0.023). A larger context budget is the obvious next experiment.

## Latency

Retrieval, each arm alone on a fixed seeded sample, same 4-thread cap ([method](results/finmultihopqa/README.md#latency)):

| Arm | p50 | p95 |
| --- | ---: | ---: |
| `vector` | 29 ms | 38 ms |
| `vector_filtered` | 1.86 s | 2.45 s |
| `selfgraph_stock` (n = 50) | 9.18 s | 11.32 s |
| `hybrid` | pending | pending |
| `hybrid_no_walk` | pending | pending |

## Cost

| | |
| --- | --- |
| Graph ingest (one-off) | **$14.50** real spend: 1,385 `claude-sonnet-5-5` calls, 4.07M input + 0.64M output tokens |
| Answer per question | $0.025–0.030 at list price; $0 charged (subscription transport) |
| Vector index | $0 (local model) |

## Method and fairness

- **Selection.** The [FinMultiHopQA slice](datasets/finmultihopqa/freeze_slice.py) covers 8 companies, 2,143 passages and 1,948 retrieval questions from the official test split. Tuning used only 90 dev questions.
- **Controls.** Every arm uses the same source text, prompt, answer model (`claude-sonnet-5-5` via `claude -p`), estimated 6,000-token evidence budget and grader. The estimator collapses whitespace for counting, but the model receives padded tables unchanged. Actual input tokens can exceed the budget.
- **Grading.** We use a single unofficial judge (`gpt-5.6-luna` via Codex). The paper uses an ensemble.
- **Freeze.** We discarded the provisional run unscored. [Post-freeze review fixes](docs/DESIGN.md#post-freeze-review-fixes) corrected table token estimates, passage ranking after chunk deduplication, year matching and error-rate highlighting before official scoring.
- **Resume.** For `selfgraph_stock`, rerunning the same answer command retains completed answers and retries throttled questions. See the [runner notes](engine/generation/README.md).

## Reproduce

Save the [official test Parquet](https://huggingface.co/datasets/domyn/FinMultiHopQA) as `data/finmultihopqa/test.parquet`. FinMultiHopQA is CC-BY-NC. Benchmark text stays local and is excluded from this repository.

```bash
make setup
make freeze
make check
make vector-index
```

**Replay** requires saved run manifests and responses in `results/finmultihopqa/`, which are absent from a clean checkout. `make eval` recomputes scores from those files without model calls.

**Fresh runs cost money.** Set `MAX_USD` to a positive dollar cap per command and configure model credentials. Use a new graph namespace for ingestion and keep it for retrieval. Plain `make ingest` uses a stand-in extractor. The paid commands below build the graph and regenerate responses from saved run settings. For an initial run, see the [answer runner](engine/generation/README.md).

```bash
export CROSSHOLD_STORE=hydradb
export CROSSHOLD_NAMESPACE=finmultihopqa
make ingest REAL_API=1 MAX_USD="${MAX_USD:?Set a dollar cap}" \
  INGEST_ARGS="--store $CROSSHOLD_STORE --namespace $CROSSHOLD_NAMESPACE"
make eval-fresh REAL_API=1 MAX_USD="${MAX_USD:?Set a dollar cap}"
```

## SelfGraph contributions

Bugs we found in SelfGraph while building Crosshold, reported and fixed upstream:

| Issue | Fix | Status |
| --- | --- | --- |
| [#1470](https://github.com/hydra-db/selfgraph/issues/1470) Citations split on abbreviations | [PR #1492](https://github.com/hydra-db/selfgraph/pull/1492) | Merged |
| [#1495](https://github.com/hydra-db/selfgraph/issues/1495) Split Markdown tables lose their headers | [PR #1504](https://github.com/hydra-db/selfgraph/pull/1504) | Merged |
| [#1547](https://github.com/hydra-db/selfgraph/issues/1547) Quoted `fetch` method keys link to the wrong endpoint | [PR #1557](https://github.com/hydra-db/selfgraph/pull/1557) | Open |
| [#1552](https://github.com/hydra-db/selfgraph/issues/1552) Code index retires files it could not read | | Approved for PR |
| [#1553](https://github.com/hydra-db/selfgraph/issues/1553) Retry after a failed source retire loses the displaced fact | | Approved for PR |
| [#1572](https://github.com/hydra-db/selfgraph/issues/1572) Read-only MCP server on Neo4j writes schema | | Approved for PR |

## More

- [Go-to-market](docs/GTM.md): who it is for, the pain, alternatives, pricing hypothesis and pilot plan
- [Design and evaluation protocol](docs/DESIGN.md)
- [Deploying the demo](docs/DEPLOY.md)

## Team

- **Meraj** ([@Meraj-08](https://github.com/Meraj-08)): graph retrieval, HydraDB and SelfGraph, FinMultiHopQA.
- **Kamran** ([@MohamedKamran](https://github.com/MohamedKamran)): vector baselines, evaluation runner, Fin-RATE, frontend.

## License

The code is MIT licensed; see [LICENSE](LICENSE). The benchmark data is not ours and keeps its own terms.
