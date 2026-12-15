# ![Crosshold — Graph RAG for SEC 10-K filings](docs/img/banner.jpg)

**Crosshold beats vector RAG on FinMultiHopQA's official test split: Recall@10 0.584 vs 0.430 (+0.155, 95% CI +0.140 to +0.169, n = 1,948); fully correct answers 14.4% vs 8.6% (n = 360) · Live: https://crosshold.vercel.app/**

| | Recall@10 (n = 1,948) | Complete chains (n = 1,948) | Fully correct (n = 360) | p50 retrieval latency |
| --- | ---: | ---: | ---: | ---: |
| Plain vector RAG | 0.430 | 0.221 | 8.6% | 29 ms |
| Filtered vector baseline | 0.588 | 0.344 | 14.2% | 1.86 s |
| **Crosshold hybrid** | **0.584** | **0.338** | **14.4%** | **4.59 s** |

Crosshold beats plain vector RAG and ties the filtered baseline.

**A company- and year-filtered vector baseline ties it (Recall@10 0.588; 14.2% fully correct). The graph's value is cited cross-company paths and the filing timeline, not extra recall.**

Crosshold shows what connects the companies on a watchlist. Follow the path through a shared contract, venture or regulation to the cited 10-K passage, and see how successive filings describe the same fiscal period. Built on [HydraDB](https://github.com/hydra-db/hydradb) and [SelfGraph](https://github.com/hydra-db/selfgraph).

**Article:** [On SEC filings, a filtered baseline tied our graph RAG. Here is what the graph actually buys you.](https://x.com/Merajamz/status/2132710348574622183) · [Illustrated in-repo write-up](docs/x_article.md) covering setup, worked Chevron & Disney evidence, latency tradeoff, and limits.

[![Live demo](https://img.shields.io/badge/demo-live-2ea44f)](https://crosshold.vercel.app/)
[![Benchmark](https://img.shields.io/badge/benchmark-FinMultiHopQA-1f6feb)](https://huggingface.co/datasets/domyn/FinMultiHopQA)
[![Split](https://img.shields.io/badge/split-official%20test%20·%201%2C948%20questions-1f6feb)](results/finmultihopqa/README.md)
[![Frozen](https://img.shields.io/badge/frozen-freeze--fmqa--v2-6e7781)](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2)
[![Go-to-market](https://img.shields.io/badge/go--to--market-docs%2FGTM.md-8250df)](docs/GTM.md)
[![License](https://img.shields.io/badge/license-MIT-6e7781)](LICENSE)

## Submission checklist

1. [Try Crosshold](https://crosshold.vercel.app/) and follow a citation to a filing.
2. [Benchmark harness](benchmark/) · Reproduce the FinMultiHopQA scores with `make eval`.
3. [Technical walkthrough with screen and camera](https://youtu.be/F-cWXCUxpis) · [`launch/Crosshold-Walkthrough.mp4`](launch/Crosshold-Walkthrough.mp4)
4. [Social launch video](https://x.com/Merajamz/status/2132710348574622183) · [`launch/Crosshold-Launch-1080p.mp4`](launch/Crosshold-Launch-1080p.mp4)
5. [Open-source repository](https://github.com/Meraj-08/crosshold) · [MIT licence](LICENSE)

## At a glance

<!-- TODO(Kamran): add a screenshot or short GIF of the live demo here (Research view following a cross-company path, then Filing history). -->

| | |
| --- | --- |
| **Use it** | https://crosshold.vercel.app/ · [Research](https://crosshold.vercel.app/#/ask) · [Filing history](https://crosshold.vercel.app/#/history) · [Benchmarks](https://crosshold.vercel.app/#/benchmarks) |
| **Walkthrough** | [Watch on YouTube](https://youtu.be/F-cWXCUxpis) ([`launch/Crosshold-Walkthrough.mp4`](launch/Crosshold-Walkthrough.mp4)) · [Article on X](https://x.com/Merajamz/status/2132710348574622183) ([in-repo](docs/x_article.md)) |
| **Who it is for** | Buy-side and credit analysts covering a cross-sector watchlist. Persona, pain, pricing hypothesis and pilot plan: **[docs/GTM.md](docs/GTM.md)** |
| **Headline** | Complete evidence chains 0.221 → 0.338 (+53%) and fully correct answers 1.7× plain vector RAG |
| **The catch** | The filtered baseline ties us, and the graph walk adds no measurable retrieval value. See [Where we lose](#where-we-lose-and-limits). |
| **Evidence** | [`results/finmultihopqa/`](results/finmultihopqa/README.md): every score with intervals and paired tests, frozen at tag [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2) (`6193ce5`) |
| **Rerun** | `git clone … && make eval` replays the FinMultiHopQA scores from a fresh clone, with no keys, and ends with `ALL METRICS MATCH THE PUBLISHED SCORES` ([Reproduce](#reproduce)) |

## Judge it in 90 seconds

**The buyer's question:** *"Which other companies on my watchlist is Chevron tied to by contract or ownership, and where does each filing say so?"*

1. **Ask it.** Open [Research](https://crosshold.vercel.app/#/ask) and click the three example questions: Southern Company supplying Chevron at Pascagoula (customer contract), ConocoPhillips and Chevron in the Alba venture (joint venture), and Hess connecting Chevron and ExxonMobil at Stabroek (a contract right over Chevron's deal). Each answer draws the relationship path between the companies.
2. **Open the evidence.** Each step of the path opens the passage behind it, with the filing and page. The hosted demo shows a summary of each passage, because benchmark text stays out of the public site; the filings' own words are quoted [below](#what-only-the-graph-shows).
3. **Check the dates.** Open [Filing history](https://crosshold.vercel.app/#/history) and pick a "public as of" date: Disney's segment change shows which filings were public on that day.
4. **Check the numbers.** [Benchmarks](https://crosshold.vercel.app/#/benchmarks) shows every system on every question, and [`results/finmultihopqa/README.md`](results/finmultihopqa/README.md) has the same figures with intervals. To replay them yourself: `git clone https://github.com/Meraj-08/crosshold.git && cd crosshold && make eval` (no keys, about 2.5 minutes).

## Results

FinMultiHopQA official test split, frozen at [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2). Every arm uses the same passages, prompt, answer model (`claude-sonnet-5-5`), top 10 and 6,000-token evidence budget.

| Arm | What it is | Fully correct¹ | Mean score / 10¹ | Recall@10² | Complete chain@10² | $ / answer³ | p50 latency⁴ | p95 latency⁴ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `vector` | Dense vector search (required baseline) | 8.6% | 3.60 | 0.430 | 0.221 | $0.0295 | 29 ms | 38 ms |
| `vector_filtered` | Dense + keyword, company and year filter, reranker (fair control) | 14.2% | 4.45 | **0.588** | **0.344** | $0.0303 | 1.86 s | 2.45 s |
| `selfgraph_stock` | SelfGraph retrieval as shipped | 8.6% | 3.47 | 0.353 | 0.134 | $0.0247 | 9.18 s | 11.32 s |
| **`hybrid`** | `vector_filtered`'s list, re-ranked by the HydraDB graph (main system) | 14.4% | 4.44 | 0.584 | 0.338 | $0.0303 | 4.59 s | 6.45 s |
| `hybrid_no_walk` | `hybrid` with the graph walk off (no-graph control) | **15.3%** | **4.47** | 0.584 | 0.336 | $0.0300 | 3.99 s⁵ | 5.23 s⁵ |

1. Answer accuracy on the 360-question judged sample (20 questions from each of 18 partitions, mirroring the [paper's expert calibration](https://arxiv.org/abs/2510.02906)). Judge: `gpt-5.6-luna` via Codex, an unofficial single judge. Fully correct = 10/10. 95% intervals: `vector` [6.1, 12.0], `vector_filtered` [10.9, 18.1], `selfgraph_stock` [6.1, 12.0], `hybrid` [11.2, 18.5], `hybrid_no_walk` [11.9, 19.4].
2. Retrieval on all 1,948 reported questions. Complete chain = every required passage in the top 10.
3. Answer generation at list price, from the 360-question run; $0 was charged (subscription transport). The graph ingest is a one-off $14.50, amortised separately in [Cost](#cost).
4. Retrieval only, each arm alone on a fixed seeded sample with the same 4-thread cap: n = 150 for `vector` and `vector_filtered`, 50 for `selfgraph_stock`, 100 for `hybrid` and `hybrid_no_walk` ([method](results/finmultihopqa/README.md#latency)).
5. `hybrid_no_walk` was measured on its fourth attempt (load 4.8–6.5); its first three attempts passed the machine-load limit of 8 and are not used.

![FinMultiHopQA, 1,948 questions. Recall@10: vector 0.430, selfgraph_stock 0.353, hybrid 0.584, hybrid_no_walk 0.584, vector_filtered 0.588. Complete chain@10: 0.221, 0.134, 0.338, 0.336, 0.344.](docs/img/results-chart.svg)

<details>
<summary>Chart source and PNG</summary>

Generated by [`docs/img/results-chart.py`](docs/img/results-chart.py) from the numbers in the table above (PNG: [`results-chart.png`](docs/img/results-chart.png)). The same data as a mermaid chart:

```text
xychart-beta
    title "Recall@10 (bars), complete chain (line)"
    x-axis ["vector", "selfgraph_stock", "hybrid", "hybrid_no_walk", "vector_filtered"]
    y-axis "Score" 0 --> 0.7
    bar [0.430, 0.353, 0.584, 0.584, 0.588]
    line [0.221, 0.134, 0.338, 0.336, 0.344]
```

</details>

**Paired differences**, `hybrid` minus each arm on the same questions (bootstrap 95% intervals, 2,000 resamples, seed `20261213`):

| `hybrid` vs | Recall@10 (1,948) | Complete chain@10 (1,948) | Fully correct (360) |
| --- | ---: | ---: | ---: |
| `vector` | **+0.155** [+0.140, +0.169] · **+36%** | **+0.117** [+0.099, +0.135] · **+53%** | **+5.8 pts** [+2.8, +8.9], p < 0.001 · **1.7×** |
| `vector_filtered` | −0.003 [−0.008, +0.002], p = 0.20 · tie | −0.006 [−0.013, +0.002], p = 0.15 · tie | +0.3 pts [−2.2, +2.8], p = 0.83 · tie |
| `hybrid_no_walk` | +0.001, p = 0.69 · tie | +0.002, p = 0.39 · tie | −0.8 pts, p = 0.61 · tie |

### By question type

Recall@10 on all 1,948 questions; fully correct answers on the 360 judged questions. Full breakdown, with complete chains, mean scores and paired intervals per group: [`results/finmultihopqa/analysis_v2.md`](results/finmultihopqa/analysis_v2.md).

| Group | n (1,948 / 360) | Recall@10 · vector | Recall@10 · filtered | Recall@10 · **hybrid** | Fully correct · vector | Fully correct · filtered | Fully correct · **hybrid** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 1,948 / 360 | 0.430 | 0.588 | 0.584 | 8.6% | 14.2% | 14.4% |
| 2-hop | 562 / 120 | 0.462 | 0.634 | 0.631 | 12.5% | 23.3% | 22.5% |
| 3-hop | 1,386 / 240 | 0.417 | 0.569 | 0.566 | 6.7% | 9.6% | 10.4% |
| Cross-company | 502 / 120 | 0.276 | 0.401 | 0.405 | 3.3% | 4.2% | 3.3% |
| Cross-year | 826 / 120 | 0.486 | 0.647 | 0.641 | 7.5% | 14.2% | 15.0% |
| Within one filing | 620 / 120 | 0.480 | 0.660 | 0.654 | 15.0% | 24.2% | 25.0% |
| Qualitative | 880 / 180 | 0.489 | 0.626 | 0.627 | 8.9% | 12.8% | 14.4% |
| Quantitative | 1,068 / 180 | 0.381 | 0.556 | 0.550 | 8.3% | 15.6% | 14.4% |

Hybrid beats plain vector on retrieval in every group and ties the filtered baseline in every group. Cross-company questions are the hardest for everyone: about 3–4% fully correct, whichever system answers.

## Where we lose, and limits

- **The fair control ties us.** `vector_filtered` matches `hybrid` on recall, complete chains and answers, and ranks the first relevant passage higher (MRR 0.578 vs 0.550, p < 1e−8). The design doc [predicted this tie](docs/DESIGN.md#systems-compared) before the test.
- **The graph walk adds nothing measurable.** `hybrid` and `hybrid_no_walk` tie on every retrieval and answer measure. Most of the gain over plain RAG is company and year scoping (`vector_filtered` alone: +0.158 Recall@10).
- **Cross-company questions are hard for everyone.** Every arm answers only 3.3–5.8% of them fully correctly (n = 120 per arm), against 24.2–26.7% within one filing for `vector_filtered` and both hybrids ([judged report](results/finmultihopqa/report_v2_test_judged.txt)). On all 1,948 questions, `hybrid`'s complete chains reach 0.177 cross-company vs 0.387 cross-year ([retrieval report](results/finmultihopqa/report_v2_retrieval.txt)).
- **On Fin-RATE, the paper's own pipelines beat us on accuracy at 5–14× the cost:** 20.6% vs our 10.3%. They hand the model 5 whole sections (~51k tokens) where we hand 6,000 tokens. Retrieval is tied: its best retriever, BM25+R, puts gold in the top 10 for 66.8% of questions against our 65.1–65.3% ([Fin-RATE](#fin-rate--supplementary)).
- **One unofficial judge.** The paper uses a judge ensemble; we use `gpt-5.6-luna` alone, with one prompt and seed for every arm. Comparisons between arms hold better than the absolute percentages.
- **Token budget caveat.** The 6,000-token estimator collapses whitespace for counting, but the model receives padded tables unchanged, so actual input can exceed the budget.
- **SelfGraph's stock retrieval alone is below plain vector search** on recall and complete chains (it ranks its first hit higher: MRR 0.445 vs 0.405).

## What only the graph shows

The benchmark scores retrieval. The product case is the path between companies and the dated record, which a ranked passage list does not show. Three cross-company links in the corpus:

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

## How a question is answered

<a href="docs/img/answer-flow.svg?raw=true"><img src="docs/img/answer-flow.svg" width="100%" alt="How a question is answered: a question draws a vector list from the vector and keyword index of the filing passages, scoped to its companies and years and reranked, and a graph walk over the HydraDB graph built by SelfGraph, from the entities it names. The graph re-ranks the list: a passage rises up to 5 places, plus at most 1 bridge passage. The answer model gets the top passages within 6,000 tokens and returns the answer, the graph path and the cited filings."></a>

<sub>On a phone, tap the diagram to open it full size.</sub>

Crosshold reads every filing passage twice: SelfGraph turns it into entities and relations in HydraDB, and a vector and keyword index keeps the text searchable.

For a question, Crosshold first finds passages from the companies and years it names, then walks the graph from the companies and entities it mentions. The graph can move a passage it reached up the list, at most five places, and add one bridge passage the list missed. The answer comes back with the graph path and the cited passages, each with its source filing.

A control, `hybrid_no_walk`, switches the walk off and keeps everything else, so the walk's contribution is measured on its own ([results](#results)).

<details>
<summary>Diagram source and PNG</summary>

Rendered with mermaid-cli from [`docs/img/answer-flow.mmd`](docs/img/answer-flow.mmd) and [`docs/img/mermaid-config-answer-flow.json`](docs/img/mermaid-config-answer-flow.json) (PNG: [`answer-flow.png`](docs/img/answer-flow.png)). The frozen configuration is in [`engine/hybrid/README.md`](engine/hybrid/README.md#frozen-configuration-freeze-fmqa-v2).

```text
flowchart LR
    D[("Vector + keyword index<br/>of the filing passages")]
    Q["Question"]
    C[("HydraDB graph<br/>built by SelfGraph")]
    D --> V["Vector list, reranked<br/>scoped to its companies + years"]
    Q --> V
    Q --> E["Graph walk<br/>from the entities it names"]
    C --> E
    V --> G["Graph re-ranks the list<br/>up 5 places, +1 bridge"]
    E --> G
    G --> H["Answer model, 6,000 tokens<br/>answer + graph path + cited filings"]
```

</details>

## How it works

<p align="center"><img src="docs/img/architecture.svg" width="640" alt="Architecture: 24 SEC 10-K filings (8 companies, 2,143 passages) feed SelfGraph extraction (claude-sonnet-5-5, 1,385 calls, 14.50 USD) into a HydraDB graph (4,328 nodes, 12,299 edges) and a vector index (bge-base-en-v1.5 + BM25, 5,053 chunks). vector_filtered feeds hybrid (graph re-rank + one bridge passage) and hybrid_no_walk (no-graph control); answers by claude-sonnet-5-5 (top 10, 6,000 tokens), judged by gpt-5.6-luna (unofficial)."></p>

<details>
<summary>Diagram source and PNG</summary>

Rendered with mermaid-cli from [`docs/img/architecture.mmd`](docs/img/architecture.mmd) and [`docs/img/mermaid-config.json`](docs/img/mermaid-config.json) (PNG: [`architecture.png`](docs/img/architecture.png)):

```text
flowchart TB
    F["24 SEC 10-K filings<br/>8 companies · 2,143 passages"]
    F --> X["SelfGraph extraction<br/>claude-sonnet-5-5<br/>1,385 calls · 14.50 USD"]
    X --> G[("HydraDB graph<br/>4,328 nodes · 12,299 edges")]
    F --> V[("Vector index<br/>bge-base-en-v1.5 + BM25<br/>5,053 chunks")]
    V --> VF["vector_filtered<br/>company + year filter, reranker"]
    VF --> H["hybrid<br/>graph re-rank + one bridge passage"]
    G --> H
    VF --> HN["hybrid_no_walk<br/>no-graph control"]
    H --> L["Answers<br/>claude-sonnet-5-5 · top 10 · 6,000 tokens"]
    HN --> L
    VF --> L
    L --> J["Judge<br/>gpt-5.6-luna (unofficial)"]
```

</details>

- **Graph.** SelfGraph extracts entities and relations from each passage and writes them to HydraDB. The scored run replayed the same extraction into Kuzu at $0.
- **Main arm.** `hybrid` takes `vector_filtered`'s ranked list and lets the graph re-rank it within a bound: a graph-reached passage rises at most five places, and at most one bridge passage is inserted, reached from two or more entities the question names ([design](docs/DESIGN.md#systems-compared)).
- **Controls.** `hybrid_no_walk` is the same with the walk off, and `vector_filtered` is the same list with no graph at all. `vector` and `selfgraph_stock` run the same answer step (not drawn above).
- **Product.** The [backend](backend/README.md) serves the Research, Filing history and Benchmarks views of the [frontend](frontend/README.md).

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

| Pipeline | Gold in top 10 | Accuracy | Input tokens / answer | $ / answer |
| --- | ---: | ---: | ---: | ---: |
| Paper BM25+R, 5 whole chunks (200-question sample) | 66.8% | 31.0% | 153,659 | $0.316 |
| Paper VF+R, 5 whole chunks | 36.0% | 20.6% | 51,141 | $0.109 |
| Our `hybrid` | 65.1% | 10.3% | 8,321 | $0.023 |

Retrieval is tied with the paper's best retriever. Its accuracy lead comes from handing the model far more text at 5–14× the cost. A larger context budget is the obvious next experiment.

## Cost

| | |
| --- | --- |
| Graph ingest (one-off) | **$14.50** real spend: 1,385 `claude-sonnet-5-5` calls, 4.07M input + 0.64M output tokens. Amortised: $0.0074 per reported question (÷ 1,948) or $0.040 per test question (÷ 360) |
| Answer per question | $0.025–0.030 at list price; $0 charged (subscription transport) |
| Vector index | $0 (local model) |

## Method and fairness

- **Selection.** The [FinMultiHopQA slice](datasets/finmultihopqa/freeze_slice.py) covers 8 companies, 2,143 passages and 1,948 retrieval questions from the official test split. Tuning used only 90 dev questions.
- **Controls.** Every arm uses the same source text, prompt, answer model (`claude-sonnet-5-5` via `claude -p`), estimated 6,000-token evidence budget and grader.
- **Grading.** We use a single unofficial judge (`gpt-5.6-luna` via Codex). The paper uses an ensemble.
- **Freeze.** We discarded the provisional run unscored. [Post-freeze review fixes](docs/DESIGN.md#post-freeze-review-fixes) corrected table token estimates, passage ranking after chunk deduplication, year matching and error-rate highlighting before official scoring.
- **Resume.** For `selfgraph_stock`, rerunning the same answer command retains completed answers and retries throttled questions. See the [runner notes](engine/generation/README.md).

## Reproduce

**FinMultiHopQA scores from a fresh clone, with no keys**

```bash
git clone https://github.com/Meraj-08/crosshold.git && cd crosshold && make eval
```

`make eval` replays the committed per-question rows in [`results/finmultihopqa/rows_v2/`](results/finmultihopqa/README.md#reproduce-every-number-from-a-clean-clone) with the committed frozen ids and gold passage ids. It needs only the Python standard library: no `uv sync`, no `data/`, no keys, no network and no model. It re-scores `scores_v2_retrieval.json`, `scores_v2_test.json` and `scores_v2_test_judged.json`, compares every metric, interval, paired test, cost and latency exactly with the committed files, and ends with `ALL METRICS MATCH THE PUBLISHED SCORES`. It takes about 2.5 minutes on one core.

The rows hold question ids, ranked passage ids, tokens, latency, cost and the judge's label and score, but **no text**: no question, answer, reference or passage. FinMultiHopQA is CC-BY-NC, so benchmark text and generated answers stay out of the repository.

| You also have | You can | How |
| --- | --- | --- |
| Nothing | Replay and check every reported number | `make eval` |
| The public test Parquet (free) | Rebuild the frozen slice and check it against the committed manifest, then build the vector index at $0 | `make setup`, `make freeze`, `make check`, `make vector-index` |
| Model access and a dollar cap | Rebuild the graph (about $14.50 at list price) and regenerate answers from the saved run settings | `make ingest REAL_API=1 MAX_USD=…`, then `make eval-fresh REAL_API=1 MAX_USD=…` |

For the Parquet route, save the [official test Parquet](https://huggingface.co/datasets/domyn/FinMultiHopQA) as `data/finmultihopqa/test.parquet`, then:

```bash
make setup
make freeze
make check
make vector-index
```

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
| [#1547](https://github.com/hydra-db/selfgraph/issues/1547) Quoted `fetch` method keys link to the wrong endpoint | [PR #1557](https://github.com/hydra-db/selfgraph/pull/1557) | Merged |
| [#1552](https://github.com/hydra-db/selfgraph/issues/1552) Code index retires files it could not read | | Approved for PR |
| [#1553](https://github.com/hydra-db/selfgraph/issues/1553) Retry after a failed source retire loses the displaced fact | [PR #1622](https://github.com/hydra-db/selfgraph/pull/1622) | Open |
| [#1572](https://github.com/hydra-db/selfgraph/issues/1572) Read-only MCP server on Neo4j writes schema | [PR #1621](https://github.com/hydra-db/selfgraph/pull/1621) | Merged |

## More

- **[Go-to-market](docs/GTM.md):** who it is for, the pain, alternatives, pricing hypothesis and pilot plan
- [Design and evaluation protocol](docs/DESIGN.md)
- [Deploying the demo](docs/DEPLOY.md)

## Team

- **Meraj** ([@Meraj-08](https://github.com/Meraj-08)): graph retrieval, HydraDB and SelfGraph, FinMultiHopQA.
- **Kamran** ([@MohamedKamran](https://github.com/MohamedKamran)): vector baselines, evaluation runner, Fin-RATE, frontend.

## License

The code is MIT licensed; see [LICENSE](LICENSE). The benchmark data is not ours and keeps its own terms.
