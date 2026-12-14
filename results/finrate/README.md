# Fin-RATE results — SUPPLEMENTARY

Fin-RATE has no designated official test split, so these numbers are reported apart from FinMultiHopQA.
Population, corpus and freeze: [datasets/finrate/README.md](../../datasets/finrate/README.md).
Scoring rules: [evaluation/finrate/README.md](../../evaluation/finrate/README.md).

**No answer-accuracy claim.** No judge labels exist for these answers, so the tables give retrieval and
citation metrics only (parent-section level, as the scorer defines them).

## Run

| | |
| --- | --- |
| Code | `kamran/finrate-results` = `freeze-fmqa-v2` + PR #12 (dated filing links, header fix) + `evaluation/finrate/window_run.py` |
| Corpus | main's freeze: VLO, PSX, RL, VFC, FIGS; 1,863 sections; 786 questions (39 dev, 747 held-out) |
| Graph | Kuzu, replayed from the shared `claude-sonnet-5-5` extraction cache: 1,863/1,863 sections, 5,638/5,638 pieces from cache, $0, 187 dated Filing nodes |
| Vector index | `BAAI/bge-base-en-v1.5`, 26,875 chunks |
| Windowing | `finrate-bm25-v1` for every arm |
| Answers | `claude-sonnet-5-5` via `claude -p` (subscription), same prompt, top 10, 6,000-token budget, for every arm |
| Completeness | 3,930 / 3,930 answers (5 arms × 786), 0 failures |
| Cost | $83.46 at list price, all five arms and both splits (not charged: subscription transport) |

Rebuild: `make freeze check DATASET=finrate`, `make ingest DATASET=finrate REAL_API=1 MAX_USD=5
INGEST_ARGS="--store kuzu:<path>"` with `CROSSHOLD_LLM_TRANSPORT=claude-code` (replays from the cache), then
`uv run python evaluation/finrate/window_run.py --group vectors --max-usd 110` and
`... --group graph --store kuzu:<path> --namespace finrate --max-usd 110`, then
`make score DATASET=finrate SPLIT=retrieval ARMS="vector_filtered vector hybrid hybrid_no_walk selfgraph_stock" SCORE_ARGS="--window-version finrate-bm25-v1"`.
Full outputs with 95% intervals and every paired test: `scores_finrate-bm25-v1_retrieval.json`, `scores_finrate-bm25-v1_dev.json`.

## Held-out (747 questions)

| Arm | Recall@10 | Complete chain | MRR@10 | Citation recall | Citation precision | Cost / answer | Median latency |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vector_filtered` | **0.506** | **0.387** | **0.354** | **0.428** | 0.278 | $0.0228 | 8.2 s |
| `hybrid_no_walk` | 0.505 | 0.384 | 0.349 | 0.428 | 0.277 | $0.0230 | 9.5 s |
| `hybrid` | 0.499 | 0.378 | 0.346 | 0.427 | **0.281** | $0.0228 | 14.8 s |
| `selfgraph_stock` | 0.341 | 0.232 | 0.326 | 0.318 | 0.255 | $0.0158 | 39.7 s |
| `vector` | 0.337 | 0.229 | 0.216 | 0.296 | 0.212 | $0.0217 | 5.9 s |

Paired differences (2,000-replicate bootstrap, sign test p):

- `vector_filtered` vs `hybrid`: recall +0.007 (p = 0.048), chain +0.009 (p = 0.09), MRR +0.008 (p = 0.20),
  citation recall 0.000 (p = 0.99). Effectively tied; the small recall edge is `vector_filtered`'s.
- `vector_filtered` vs `hybrid_no_walk`: every difference ≤ 0.005, p ≥ 0.4. Tied.
- `hybrid` vs `hybrid_no_walk`: recall −0.006 (p = 0.006). The walk does not help here.
- `hybrid` vs `selfgraph_stock`: recall +0.158 (p ≈ 1e-18), chain +0.146, citation recall +0.109.
- `vector_filtered` vs `vector`: recall +0.169 (p ≈ 1e-29), chain +0.158.

By task, Recall@10:

| Arm | DR-QA (244) | EC-QA (141) | LT-QA (362) |
| --- | --- | --- | --- |
| `vector_filtered` | 0.623 | 0.180 | 0.553 |
| `hybrid_no_walk` | 0.623 | 0.182 | 0.551 |
| `hybrid` | 0.623 | 0.176 | 0.542 |
| `selfgraph_stock` | 0.488 | 0.123 | 0.327 |
| `vector` | 0.398 | 0.116 | 0.382 |

EC-QA stays low for every arm: its questions need several long sections from two companies, more than the
6,000-token budget holds (see the dataset README).

## Reading

- The company-and-date filter is what matters: `vector_filtered` and both hybrids (whose vector list is the filtered
  one since `freeze-fmqa-v2`) are 0.17 recall above plain `vector`.
- The graph adds nothing measurable on top of that list here, and the walk costs a little recall and ~5 s.
- Stock SelfGraph retrieval alone is far behind and the slowest arm.
- Latency was measured with all graph arms running concurrently on one laptop and retrieval partly precomputed
  (below), so compare medians loosely.

## Disclosures

- `selfgraph_stock` retrieval takes ~30 s a question on this graph. Its held-out retrievals were precomputed in
  parallel into the run's own retrieval cache (same retrieve function, arguments and cache key as
  `engine/generation/run.py`), partly on a Colab CPU VM, each worker on a byte-identical copy of the Kuzu graph.
  The run then read them from that cache.
- Graph arms ran on local Kuzu, not HydraDB. FinMultiHopQA showed the two within 0.004 recall.
- Dev (39) was run but not used for tuning; dev scores are in `scores_finrate-bm25-v1_dev.json`.
