# Fin-RATE results — SUPPLEMENTARY

Fin-RATE has no designated official test split, so these numbers are reported apart from FinMultiHopQA.
Population, corpus and freeze: [datasets/finrate/README.md](../../datasets/finrate/README.md).
Scoring rules: [evaluation/finrate/README.md](../../evaluation/finrate/README.md).

Answer accuracy comes from an **unofficial judge**: Claude Opus 5.5 through `claude -p`, grading against Fin-RATE's
reference answer and key points with the FinMultiHopQA judge prompt unchanged. It is from the same model family as
the answer model, so it may favour that model's style; it grades every arm the same way, so comparisons between
arms hold better than the absolute numbers. Fin-RATE's own judge (a GPT model) was not run.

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

## Answer accuracy (held-out, 747; unofficial Opus judge)

| Arm | Correct | Partial | Score / 10 | DR-QA correct | EC-QA correct | LT-QA correct |
| --- | --- | --- | --- | --- | --- | --- |
| `hybrid` | **0.124** [0.103, 0.150] | 0.469 | 3.29 | **0.246** | 0.007 | 0.088 |
| `hybrid_no_walk` | 0.123 [0.102, 0.149] | 0.471 | **3.31** | 0.238 | 0.007 | **0.091** |
| `vector_filtered` | 0.119 [0.098, 0.144] | **0.485** | **3.31** | 0.234 | 0.007 | 0.086 |
| `vector` | 0.090 [0.071, 0.112] | 0.382 | 2.55 | 0.201 | 0.000 | 0.050 |
| `selfgraph_stock` | 0.078 [0.061, 0.099] | 0.369 | 2.36 | 0.184 | 0.000 | 0.036 |

- The three arms on the fused list are tied on answers: every pairwise difference ≤ 0.005 correct, p ≥ 0.35.
- Against plain `vector` they answer about 3 points more questions fully correctly (p ≤ 0.002) and score about
  0.75 higher out of 10 (p ≈ 1e-15); against `selfgraph_stock`, 4–5 points and 0.93–0.95 (p ≤ 4e-5).
- Answers are mostly partial. EC-QA (two companies, several long sections) is almost never fully correct.
- Dev (39) agrees: 0.128 correct for `vector_filtered`, both hybrids and `selfgraph_stock`, 0.051 for `vector`.
- Judge cost: 3,430 verdicts (unique answers over both splits), $49.75 at list price, not charged (subscription).

## Wrong-company and wrong-filing evidence (held-out, 747)

The plan's Fin-RATE question is whether structured retrieval cuts wrong-company and wrong-year evidence.
Each rate is the share of passages, in the context or cited by the answer, from a company the question's
evidence does not involve (wrong company), or from an evidence company but another filing (wrong filing:
another date or form, the wrong-year case, since Fin-RATE has filing dates and no fiscal years). Lower is better.

| Arm | Context wrong company | Context wrong filing | Cited wrong company | Cited wrong filing |
| --- | --- | --- | --- | --- |
| `vector_filtered` | 0.080 | 0.657 | 0.006 | **0.472** |
| `hybrid_no_walk` | 0.096 | 0.646 | 0.008 | 0.478 |
| `hybrid` | 0.104 | 0.638 | **0.004** | 0.479 |
| `selfgraph_stock` | 0.266 | **0.486** | 0.021 | 0.465 |
| `vector` | **0.043** | 0.769 | 0.005 | 0.529 |

- Answers almost never cite a wrong company: under 1% of citations for every arm except `selfgraph_stock` (2.1%).
- About half of all citations point at another filing of the right company. `vector_filtered` and both hybrids
  cut that by about 0.05 against `vector` (0.472 vs 0.529, p = 5e-6), and differ from each other by under 0.01
  (p ≥ 0.27).
- The graph does not cut wrong-company context: `hybrid` puts more wrong-company passages in context than
  `vector_filtered` (0.104 vs 0.080, p = 1e-31) and slightly fewer wrong-filing ones (0.638 vs 0.657).
- Context rates are high for every arm because about ten parent sections go into context while a question
  cites one to three, so most context comes from other filings of the same company by construction. The cited
  rates are the more meaningful ones.

**The company and year filter did not fire on Fin-RATE.** None of VLO, PSX, RL, VFC or FIGS is in
`engine/ontology/schema.py` `COMPANIES`, so a question naming "VALERO ENERGY CORP/TX" resolves no company, and the
year filter matches fiscal-year labels, which Fin-RATE does not have (the mask matches nothing and falls back to
no filter). On this benchmark `vector_filtered` and the hybrids' vector list are therefore dense + BM25 + reranker
without a filter. Their gain over `vector` comes from keyword fusion and reranking, not from company or year
structure, and this run does not test the filter. A fix needs a resolution-only alias table (adding the names to
`COMPANIES` would change the extraction prompt and break the cached extraction replay) and a filing-year filter.

## Reading

- Keyword fusion and reranking are what matter here: `vector_filtered` and both hybrids (whose vector list is the
  same one since `freeze-fmqa-v2`) are 0.17 recall above plain `vector`. Their filter did not fire on Fin-RATE (above).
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
