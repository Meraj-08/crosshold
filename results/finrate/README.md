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

## Against the Fin-RATE paper's own baselines (held-out, 747)

The paper (Jiang et al., KDD '26, [arXiv 2602.07294](https://arxiv.org/abs/2602.07294)) reports 43 companies and other
answer models and judges, so its numbers are not ours. Instead its baselines were rebuilt here, on our 5-company corpus
and questions: `evaluation/finrate/paper_baselines.py` (retrievers) and `evaluation/finrate/paper_pipeline.py`
(end-to-end RAG and judge). Full output: `paper_comparison_retrieval.json`.

- Retrievers as in its Section 4.1.2: BM25, all-MiniLM-L6-v2 (VM), finance-embeddings-investopedia (VF), equal-weight
  BM25+VF fusion (Hybrid), each with or without bge-reranker-v2-m3 over the first 20 (+R). Whole source chunks, as the
  paper ranks them; models truncate long chunks at their own maximum length. Pinned model revisions are in the script.
- End-to-end pipeline as in its Section 4.3.4 and Appendix O.1: the top 5 whole chunks and its answer prompt. The two
  retrievers were chosen from the paper, before any answer: VF+R (`paper_rag`, its best end-to-end, Table 4) and BM25+R
  (`paper_rag_bm25`, its best on DR-QA and LT-QA, Table 3). The answer model is ours (Sonnet 5.5, `claude -p`, low
  effort), so only the pipeline differs. BM25+R's chunks average 154k input tokens, so it answered a hash-chosen
  sample of 200 held-out questions; every arm is also compared on that sample.
- Judge: the paper's prompt, verbatim from its repository (`paper_judge_prompt.txt`, pinned by hash), its labels
  (CORRECT / PARTIAL / INCORRECT / FAILURE) and its accuracy (Correct / Total). The paper fuses GPT-5, DeepSeek-V3.2 and
  Qwen3-235B; with no API keys this is one judge, Opus 5.5 through `claude -p`. Both answer and judge are Claude models.

Retrieval, the paper's metrics (Recall@10 = any gold chunk in the top 10), in %:

| Retriever | Recall@10 | Share of gold@10 | MRR@10 | DR-QA R@10 | EC-QA R@10 | LT-QA R@10 |
| --- | --- | --- | --- | --- | --- | --- |
| BM25+R (paper) | **66.8** | **51.9** | **38.4** | 55.3 | **54.6** | **79.3** |
| `vector_filtered` | 65.3 | 50.6 | 35.4 | **62.3** | 45.4 | 75.1 |
| `hybrid` | 65.1 | 49.9 | 34.6 | **62.3** | 44.7 | 74.9 |
| Hybrid+R (paper) | 63.1 | 48.5 | 36.2 | 56.1 | 53.2 | 71.5 |
| BM25 (paper) | 61.4 | 47.3 | 34.3 | 48.0 | 46.1 | 76.5 |
| `vector` | 47.4 | 33.7 | 21.6 | 39.8 | 31.9 | 58.6 |
| VM+R (paper) | 45.9 | 34.7 | 29.8 | 45.5 | 43.3 | 47.2 |
| VF+R (paper) | 36.0 | 26.4 | 21.6 | 34.4 | 34.8 | 37.6 |

Answers, the paper's judge and accuracy, in % (95% Wilson interval in the JSON):

| Arm | Questions | Accuracy | DR-QA | EC-QA | LT-QA | Failure | Input tokens / answer | Cost / answer |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `paper_rag_bm25` (BM25+R, top 5 chunks) | 200 sample | **31.0** | 51.0 | 7.0 | 31.5 | 9 | 153,659 | $0.316 |
| `paper_rag` (VF+R, top 5 chunks) | 747 | 20.6 | 43.0 | 5.7 | 11.3 | 145 | 51,141 | $0.109 |
| `hybrid` | 747 | 10.3 | 20.9 | 0.7 | 6.9 | 170 | 8,321 | $0.023 |
| `vector_filtered` | 747 | 10.0 | 19.3 | 1.4 | 7.2 | 166 | 8,291 | $0.023 |
| `vector` | 747 | 6.8 | 15.2 | 0.0 | 3.9 | 267 | 8,026 | $0.022 |

On the 200-question sample: `paper_rag_bm25` 31.0, `paper_rag` 16.5, `hybrid` 10.5, `vector_filtered` 9.5, `vector` 5.5.

- **The paper's pipelines answer far more questions correctly than ours.** `paper_rag` − `hybrid`: +10.3 points
  [+7.1, +13.5], p ≈ 5e-10; `paper_rag_bm25` − `hybrid` on the sample: +20.5 [+13.9, +27.1], p ≈ 2e-8.
- **It is not retrieval.** VF+R finds gold in the top 10 for 36% of questions against our 65%, yet its pipeline doubles
  our accuracy. It hands the model 5 whole sections (51k tokens on average) where ours hands 10 windows cut to a
  6,000-token budget (8k with the prompt). The dataset README already notes that this budget can exclude required
  sections in most EC and LT questions; the answers show the cost of that.
- On retrieval alone, the paper's BM25+R matches our arms (+1.5 Recall@10 overall): ours lead on DR-QA, it leads on
  EC-QA and LT-QA. Its dense retrievers are far behind.
- Against plain `vector`, ours still win under this judge too: `hybrid` +3.5 points, p ≈ 9e-5.
- More context costs more: `paper_rag` is ~5× our cost per answer, `paper_rag_bm25` ~14×.
- Nothing here was used to change an arm. A larger context budget is the obvious next experiment; any such run would
  be post hoc on these questions and must be labelled so.
- Cost of this comparison at list price, on the subscription (not charged): answers $157.06, judge $115.13.

## Cross-family check of the paper comparison (100 questions)

We kept the five sets of Claude Sonnet 5.5 answers fixed and changed the judge to
OpenAI `gpt-5.6-luna` through Codex. We used the same hash-pinned Fin-RATE paper
prompt as in the preceding comparison. This is a single supplementary judge.
The [summary](paper_comparison_retrieval_codex.json) records the 100 IDs sampled
with seed 20261213 from the 200 BM25+R questions, per-task counts and intervals.

| Arm | Correct / 100 | Accuracy (95% Wilson CI) | Hybrid minus arm, percentage points (95% paired bootstrap CI) | Untagged |
| --- | ---: | ---: | ---: | ---: |
| BM25+R (`paper_rag_bm25`) | 26 | 26% [18.40, 35.37] | **−16 [−25, −7]** | 0 |
| VF+R (`paper_rag`) | 11 | 11% [6.25, 18.63] | −1 [−8, +6] | 0 |
| `hybrid` | 10 | 10% [5.52, 17.44] | Reference | 0 |
| `vector_filtered` | 9 | 9% [4.81, 16.23] | +1 [−3, +6] | 1 |
| `vector` | 4 | 4% [1.57, 9.84] | **+6 [+2, +11]** | 0 |

BM25+R led hybrid, and hybrid led plain vector. The intervals for VF+R and
filtered vector both include zero. Bold intervals exclude zero across 2,000
paired question resamples per comparison (base seed 20261213, no adjustment
for multiple comparisons).

**The Claude Opus accuracies in [PR #19](https://github.com/Meraj-08/crosshold/pull/19)
are not directly comparable to this 100-question check.** Its main table uses
747 questions for VF+R, hybrid, filtered vector and vector, and 200 for BM25+R.
Its separate five-arm comparison uses 200 questions. The matched analysis below
restricts the original Claude verdicts to the exact 100 IDs used here.

All 500 answers were nonblank. They produced 482 distinct prompts and 15
identical re-asks after rubric checks. One filtered-vector answer received
FAILURE twice with all four key points missing and no valid primary error
tag. We retained FAILURE in the denominator and marked it UNTAGGED under the
[bounded re-ask rule](../../evaluation/finrate/README.md#cross-family-check-of-the-paper-comparison).
The private audit records the affected question, arm and both replies.

### Claude Opus 5.5 and OpenAI on the same 100 questions

**Both judges ranked all five arms in the same order.** BM25+R led hybrid by
23 percentage points under Claude and 16 under OpenAI. Hybrid led plain vector
by 5 and 6 points respectively. Neither judge separated hybrid from VF+R or
filtered vector at the 95% interval level.

We verified all 1,000 Claude rows against 961 distinct cached responses using
the original prompt and answer hashes. We then matched both judges by question
and arm. Each accuracy is the number correct out of 100. Differences below
are **hybrid minus the listed arm** in percentage points, with paired 95%
percentile intervals from 2,000 question resamples using the same seeds for
both judges. Bold intervals exclude zero without a multiple-comparison adjustment.

| Arm | Claude | OpenAI | Hybrid difference under Claude | Hybrid difference under OpenAI |
| --- | ---: | ---: | ---: | ---: |
| BM25+R | 32% | 26% | **−23 [−32, −13]** | **−16 [−25, −7]** |
| VF+R | 15% | 11% | −6 [−14, +1.03] | −1 [−8, +6] |
| Hybrid | 9% | 10% | Reference | Reference |
| Filtered vector | 8% | 9% | +1 [−3, +6] | +1 [−3, +6] |
| Vector | 4% | 4% | **+5 [+1, +10]** | **+6 [+2, +11]** |

The judges agreed on correctness for **480 of 500 answers** and on the exact
four-way verdict for **365 of 500**. Each agreement cell shows the raw rate
and unweighted Cohen’s κ. The last two columns count answers only that judge
marked correct. Overall agreement pools five answers per question.

| Arm | Four-way agreement (κ) | Correct vs other (κ) | Claude only | OpenAI only |
| --- | ---: | ---: | ---: | ---: |
| BM25+R | 78% (0.682) | 94% (0.855) | 6 | 0 |
| VF+R | 76% (0.666) | 94% (0.736) | 5 | 1 |
| Hybrid | 67% (0.542) | 95% (0.709) | 2 | 3 |
| Filtered vector | 73% (0.623) | 97% (0.807) | 1 | 2 |
| Vector | 71% (0.597) | 100% (1.000) | 0 | 0 |
| **Overall** | **73% (0.631)** | **96% (0.821)** | **14** | **6** |

The 20 correctness disagreements spanned 14 questions. DR-QA accounted for
12 (7 Claude only, 5 OpenAI only), EC-QA for 2 (both Claude only), and LT-QA
for 6 (5 Claude only, 1 OpenAI only). The other 115 verdict disagreements
left accuracy unchanged. Agreement alone cannot establish which judge was right.
The [matched summary](paper_comparison_matched_judges.json) contains aggregates only.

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
