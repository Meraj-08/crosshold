Live demo: https://crosshold.vercel.app/

# Crosshold

Crosshold is a graph RAG tool for financial analysts built on [HydraDB](https://github.com/hydra-db/hydradb) and [SelfGraph](https://github.com/hydra-db/selfgraph). Ask what connects companies on a watchlist, follow an evidence path through a shared investment or regulation to the cited SEC filing passages, and use the disclosure timeline to compare how successive filings describe the same fiscal period.

## Results · FinMultiHopQA

**Hybrid raised Recall@10 from 0.430 to 0.584 over plain vector RAG.** Most of the gain came from scoping retrieval by company and year. The filtered baseline effectively tied hybrid on recall and whole-chain retrieval and ranked the first relevant passage higher. The graph walk added no measurable retrieval benefit. Its value for analysts is the ability to inspect cited paths across companies.

### Official test split · 1,948 retrieval questions

Frozen at [`freeze-fmqa-v2`](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2) (`6193ce5`)

| Retrieval arm | Recall@10 | Whole-chain@10 | MRR@10 |
| --- | ---: | ---: | ---: |
| `vector` | 0.430 | 0.221 | 0.405 |
| `vector_filtered` | 0.588 | 0.344 | 0.578 |
| `selfgraph_stock` | completing | completing | completing |
| `hybrid` | 0.584 | 0.338 | 0.550 |
| `hybrid_no_walk` | 0.584 | 0.336 | 0.552 |

Recall measures the fraction of required passages retrieved. Whole-chain measures how often retrieval found every required passage. MRR measures how early the first relevant passage appeared.

**Paired comparisons** use the same questions, with 2,000 bootstrap resamples and seed `20261213`. Differences are hybrid minus the comparison arm, computed before rounding.

| Compared with | Recall@10 | Whole-chain@10 | MRR@10 |
| --- | ---: | ---: | ---: |
| `vector` | +0.155 [+0.140, +0.169] | +0.117 [+0.099, +0.135] | +0.145 |
| `vector_filtered` | −0.003 [−0.008, +0.002] (p=0.20) | −0.006 [−0.013, +0.002] (p=0.15) | −0.028 [−0.037, −0.019] (p=1e-9) |
| `hybrid_no_walk` | Tie | Tie | Tie |

### Judged sample · 360 questions (retrieval only)

| Retrieval arm | Recall@10 | Whole-chain@10 | MRR@10 |
| --- | ---: | ---: | ---: |
| `vector` | 0.411 | 0.214 | 0.396 |
| `vector_filtered` | 0.570 | 0.328 | 0.581 |
| `selfgraph_stock` | 0.376 | 0.169 | 0.448 |
| `hybrid` | 0.574 | 0.339 | 0.558 |
| `hybrid_no_walk` | 0.577 | 0.339 | 0.560 |

| Compared with | Recall@10 | Whole-chain@10 | MRR@10 |
| --- | ---: | ---: | ---: |
| `vector` | +0.163 [+0.128, +0.198] | +0.125 [+0.083, +0.169] | +0.162 |
| `vector_filtered` | +0.004 (p=0.46) | +0.011 (p=0.29) | −0.022 (p=0.035) |
| `hybrid_no_walk` | Tie | Tie | Tie |

- Answer accuracy (judge running) **[PENDING]**
- p50/p95 latency **[PENDING]**

## Fin-RATE · SUPPLEMENTARY

Fin-RATE has no official test split. On 747 held-out questions, company and date filtering again accounted for most of the gain. The [Fin-RATE run](results/finrate/README.md) used local Kuzu and scored retrieval at the parent-section level. No judge labels are available for answer accuracy.

| Arm | Recall@10 |
| --- | ---: |
| `vector_filtered` | 0.506 |
| `hybrid_no_walk` | 0.505 |
| `hybrid` | 0.499 |
| `selfgraph_stock` | 0.341 |
| `vector` | 0.337 |

## Method and fairness

- **Selection.** The [FinMultiHopQA slice](datasets/finmultihopqa/freeze_slice.py) covers 8 companies, 2,143 passages and 1,948 retrieval questions from the official test split. The 360-question judging sample takes 20 questions from each of 18 partitions, mirroring the [paper’s subject-matter expert calibration](https://arxiv.org/abs/2510.02906). Tuning used only 90 dev questions.
- **Controls.** Every arm uses the same source text, prompt, answer model (`claude-sonnet-5-5` via `claude -p`), estimated 6,000-token evidence budget and grader. The estimator collapses whitespace for counting, but the model receives padded tables unchanged. Actual input tokens can exceed the budget.
- **Grading.** We use a single unofficial judge (`gpt-5.6-luna` via Codex). The paper uses an ensemble.
- **Freeze.** We discarded the provisional run unscored. [Post-freeze review fixes](docs/DESIGN.md#post-freeze-review-fixes) corrected table token estimates, passage ranking after chunk deduplication, year matching and error-rate highlighting before official scoring.
- **Resume.** For `selfgraph_stock`, rerunning the same answer command retains completed answers and retries throttled questions. See the [runner notes](engine/generation/README.md).

**FinMultiHopQA ingestion** cost $14.50 across 1,385 Sonnet 5.5 API calls and produced 4,328 nodes and 12,299 edges.

## Reproduce FinMultiHopQA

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

- [Issue #1470](https://github.com/hydra-db/selfgraph/issues/1470) → [PR #1492](https://github.com/hydra-db/selfgraph/pull/1492) (merged)
- [Issue #1495](https://github.com/hydra-db/selfgraph/issues/1495) → [PR #1504](https://github.com/hydra-db/selfgraph/pull/1504) (merged)
