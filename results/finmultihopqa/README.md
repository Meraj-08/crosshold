# FinMultiHopQA results — official run (freeze-fmqa-v2)

Retrieval scores on the 1,948 reported questions, retrieval and answer figures on the balanced 360-question `test`
split, answer accuracy on those 360 from an alternate judge, latency, and the run manifests.

Scoring rules: [evaluation/finmultihopqa/README.md](../../evaluation/finmultihopqa/README.md).
Nothing in this directory holds benchmark text: only question ids, metrics and our settings (checked file by file, see
the end). Generated answers (`answers.jsonl`) are kept local and are not published here.

## Run

| | |
| --- | --- |
| Code | tag `freeze-fmqa-v2` = `6193ce5`, clean checkout, `uv sync`; no code, prompt or retrieval changes |
| Graph | Kuzu, namespace `fmqa-sonnet55-full-70ce62d-a71e`, replayed at $0 from the extraction cache of the HydraDB ingest |
| Ingest (graph build) | `claude-sonnet-5-5` via the Anthropic API: **$14.50 real spend**, 1,385 calls, 4.07 M input + 0.64 M output tokens, 43 min wall |
| Vector index | v2, `BAAI/bge-base-en-v1.5`, 5,053 chunks (max 512 tokens), corpus sha256 `aee88eb1…`, local, $0 |
| Retrieval | top 10, 6,000-token context budget, every arm |
| Answers | `claude-sonnet-5-5` via `claude -p` (Claude subscription, `--transport claude-code`), concurrency 5, same prompt for every arm; **$0 actual API spend** |
| Completeness | Answers: 1,800 / 1,800 (5 arms × 360), 0 failures. Retrieval split: 1,948 / 1,948 for all 5 arms, 0 failures |

Arm names: in the 1,948 files the arms appear as `standin_ret_<arm>`. Those runs used the runner's no-call stand-in
model, which the runner requires to be named `standin_*`; the retrieve functions are the real arms
(`engine.hybrid.vector_arms:vector|vector_filtered`, `engine.hybrid.arms:selfgraph_stock|hybrid|hybrid_no_walk`).

## Retrieval, 1,948 reported questions (`retrieval` split, k = 10)

| Arm | Recall@10 | Whole chain@10 | MRR@10 |
| --- | --- | --- | --- |
| `vector_filtered` | **0.588** [0.572, 0.604] | **0.344** [0.323, 0.365] | **0.578** [0.560, 0.596] |
| `hybrid` | 0.584 [0.568, 0.600] | 0.338 [0.318, 0.360] | 0.550 [0.532, 0.567] |
| `hybrid_no_walk` | 0.584 [0.568, 0.600] | 0.336 [0.316, 0.358] | 0.552 [0.534, 0.570] |
| `vector` | 0.430 [0.413, 0.447] | 0.221 [0.203, 0.240] | 0.405 [0.387, 0.423] |
| `selfgraph_stock` | 0.353 [0.338, 0.369] | 0.134 [0.120, 0.150] | 0.445 [0.426, 0.465] |

Paired differences, A − B, with the paired bootstrap 95% interval (2,000 resamples, seed 20261213) and the sign-flip /
McNemar p:

| A − B | Recall@10 | Whole chain@10 | MRR@10 |
| --- | --- | --- | --- |
| `hybrid` − `vector` | +0.155 [+0.140, +0.169] | +0.117 [+0.099, +0.135] | +0.145 [+0.127, +0.163] |
| `hybrid` − `vector_filtered` | −0.003 [−0.008, +0.002], p = 0.20 | −0.006 [−0.013, +0.002], p = 0.15 | **−0.028** [−0.037, −0.019], p < 1e−8 |
| `hybrid_no_walk` − `vector_filtered` | −0.004 [−0.009, +0.001], p = 0.11 | **−0.008** [−0.015, −0.001], p = 0.039 | **−0.026** [−0.035, −0.018], p < 1e−8 |
| `hybrid` − `hybrid_no_walk` | +0.001 [−0.003, +0.004], p = 0.69 | +0.002 [−0.003, +0.007], p = 0.39 | −0.003 [−0.008, +0.003], p = 0.37 |
| `vector_filtered` − `vector` | +0.158 [+0.144, +0.172] | +0.123 [+0.105, +0.141] | +0.173 [+0.155, +0.191] |
| `selfgraph_stock` − `vector` | −0.077 [−0.092, −0.060] | −0.087 [−0.105, −0.069] | +0.041 [+0.022, +0.060], p < 1e−4 |
| `selfgraph_stock` − `vector_filtered` | −0.235 [−0.252, −0.217] | −0.209 [−0.229, −0.189] | −0.132 [−0.152, −0.112] |

Reading: both hybrid arms beat plain `vector` clearly, tie with `vector_filtered` on recall and whole chain, and trail it
on MRR. The graph walk (`hybrid` vs `hybrid_no_walk`) makes no measurable difference. `selfgraph_stock` (graph only)
is below plain `vector` on recall and whole chain but ranks its first hit higher (MRR).

## Test split, 360 questions (balanced subset; answers generated)

| Arm | Recall@10 | Whole chain@10 | MRR@10 | Citation recall | Citation precision | Cited whole chain | List price / answer |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vector` | 0.411 | 0.214 | 0.396 | 0.376 | 0.330 | 0.164 | $0.0295 |
| `vector_filtered` | 0.570 | 0.328 | **0.581** | 0.521 | 0.436 | 0.256 | $0.0303 |
| `selfgraph_stock` | 0.376 | 0.169 | 0.448 | 0.357 | 0.350 | 0.150 | $0.0247 |
| `hybrid` | 0.574 | **0.339** | 0.558 | 0.529 | 0.442 | **0.272** | $0.0303 |
| `hybrid_no_walk` | **0.577** | **0.339** | 0.560 | **0.530** | **0.445** | 0.264 | $0.0300 |

No arm cited a passage outside its own retrieved list. Intervals and every paired test are in `scores_v2_test.json` and
`report_v2_test.txt`. On the 360 subset, `hybrid` − `vector_filtered` is +0.004 recall (p = 0.46), +0.011 whole chain
(p = 0.29) and −0.022 MRR (p = 0.035).

## Answer accuracy, 360 test questions (judged)

Judge: `gpt-5.6-luna` through `codex exec` on a ChatGPT subscription (`CROSSHOLD_JUDGE_TRANSPORT=codex`, 2 to 4
workers over the run, which does not affect verdicts; $0 API). It is an **alternate, unofficial judge**: the account rejected the proposed `gpt-5.4-mini` snapshot, and the
benchmark's own judge ensemble was not run. It grades every arm with the same prompt (sha256 `522dfc30…`), seed
20261213 and the blind triple (question, reference, candidate), so comparisons between arms hold better than the
absolute numbers. 1,527 unique triples (identical answers share one verdict), 0 blank answers.

| Arm | Correct (10/10) | Partial (1–9) | Incorrect (0) | Mean score 0–10 |
| --- | --- | --- | --- | --- |
| `vector` | 8.6% [6.1, 12.0] | 59.2% | 32.2% | 3.60 [3.27, 3.93] |
| `vector_filtered` | 14.2% [10.9, 18.1] | 65.0% | 20.8% | 4.45 [4.12, 4.78] |
| `selfgraph_stock` | 8.6% [6.1, 12.0] | 56.4% | 35.0% | 3.47 [3.14, 3.80] |
| `hybrid` | 14.4% [11.2, 18.5] | 64.2% | 21.4% | 4.44 [4.10, 4.77] |
| `hybrid_no_walk` | **15.3%** [11.9, 19.4] | 64.2% | 20.5% | **4.47** [4.13, 4.81] |

Paired differences, A − B (paired bootstrap 95% interval, 2,000 resamples; p from McNemar / sign-flip):

| A − B | Correct | Mean score |
| --- | --- | --- |
| `hybrid` − `vector` | +0.058 [+0.028, +0.089], p < 0.001 | +0.84 [+0.57, +1.11], p < 1e−7 |
| `hybrid_no_walk` − `vector` | +0.067 [+0.033, +0.100], p < 0.001 | +0.88 [+0.60, +1.17], p < 1e−7 |
| `vector_filtered` − `vector` | +0.056 [+0.025, +0.089], p < 0.001 | +0.85 [+0.57, +1.14], p < 1e−7 |
| `hybrid` − `vector_filtered` | +0.003 [−0.022, +0.028], p = 0.83 | −0.01 [−0.17, +0.14], p = 0.89 |
| `hybrid_no_walk` − `vector_filtered` | +0.011 [−0.008, +0.033], p = 0.32 | +0.03 [−0.11, +0.17], p = 0.73 |
| `selfgraph_stock` − `vector_filtered` | −0.056 [−0.092, −0.019], p = 0.003 | −0.98 [−1.27, −0.66], p < 1e−8 |
| `hybrid` − `hybrid_no_walk` | −0.008 [−0.031, +0.011], p = 0.61 | −0.04 [−0.16, +0.08], p = 0.55 |

Reading: the answers follow retrieval. Both hybrid arms and `vector_filtered` beat `vector` clearly and tie with each
other; `selfgraph_stock` is at `vector`'s level. Most answers are judged Partial: the rubric gives 10 only when every
material part is right.

**Re-asked verdicts.** The judge stores each reply before checking it. Two replies broke the rubric (label `Correct`
with score 9; 10 is required for Correct). Each was moved aside (kept), and its triple was asked again with the same
command, prompt and seed: `hybrid` `quantitative_3hop_intra_doc_type1-00463` and `vector_filtered`
`qualitative_2hop_intra_doc-00143`. No other verdict was changed. One single `codex` call timeout was resumed from the
cache. Judge reasons and per-question labels are kept private (they can quote reference answers).

## Cost per question

| | Per question | Notes |
| --- | --- | --- |
| Answer generation | $0.025–0.030 at list price (table above) | **$0 actually charged**: subscription transport. Mean input 8,795–10,884 tokens (includes `claude -p` scaffolding), output 712–865 tokens |
| Graph ingest (one-off) | $14.50 total = $0.040 per test question (÷ 360) or $0.0074 per reported question (÷ 1,948) | Graph arms only. Vector index: $0 (local model) |

## Latency

### (a) Retrieval latency: fair pass

Each arm alone, one after another, on a fixed seeded sample of `retrieval`-split questions (seed 20261213; `random.sample`
of the sorted ids; **150** questions for `vector` and `vector_filtered`, **50** for `selfgraph_stock`, **100** for `hybrid` and
`hybrid_no_walk`, chosen to fit the quiet windows available),
3 untimed warm-up questions outside the sample, no retrieval cache, the unchanged retrieve functions, the same 4-thread
cap for every arm (Kuzu and onnxruntime threads, spin-waiting off). Each arm started only when the 1-minute load was
under 4, and the load was recorded with every question; an arm whose load passed 8 was flagged and measured again.
The Codex judge (Stage 3) was running alongside `vector` and `vector_filtered`, using little CPU; `selfgraph_stock`
ran after the judge finished, and our own scoring overlapped its first minute (mostly the untimed warm-up; its first
10 timed questions have a median of 9.38 s against 9.14 s for the rest).

| Arm | p50 | p90 | p95 | Load during the arm (min / median / max) |
| --- | --- | --- | --- | --- |
| `vector` | 29 ms | 36 ms | 38 ms | 3.8 / 4.1 / 4.1 |
| `vector_filtered` | 1.86 s | 2.26 s | 2.45 s | 4.3 / 6.5 / 7.1 |
| `selfgraph_stock` (n = 50) | 9.18 s | 10.98 s | 11.32 s | 3.5 / 4.5 / 6.4 |
| `hybrid` (n = 100) | 4.59 s | 6.01 s | 6.45 s | 3.8 / 5.1 / 7.8 |
| `hybrid_no_walk` (n = 100) | **pending (machine load)** | | | all 3 attempts passed load 8; see below |

`hybrid_no_walk`, **indicative only** (not a measurement under the rules): its three attempts in the 00:00–00:45 IST
quiet window each saw the 1-minute load pass 8 (max 10.5, 10.4, 11.8; 21, 15 and 35 of 100 questions above 8). Their
p50 / p90 / p95 were 3.67 / 4.97 / 5.41 s, 3.63 / 4.77 / 5.10 s and 3.98 / 5.59 / 6.51 s. `hybrid` passed in the same
window, and earlier, under heavier load, two 150-question `hybrid` attempts were flagged (load to 25 and 45).

An earlier pass with the graph arms running in parallel and under heavy machine load is not used.

### (b) Answer latency, from the 360 answer files

| Arm | Recorded `latency_ms` p50 / p90 / p95 | Generation only p50 / p90 / p95 |
| --- | --- | --- |
| `vector` | 8.5 s / 10.9 s / 11.8 s | 8.1 s / 10.4 s / 11.0 s |
| `vector_filtered` | 29.9 s / 55.7 s / 72.4 s | 20.3 s / 42.5 s / 53.1 s |
| `selfgraph_stock` | 25.4 s / 47.7 s / 52.6 s | 10.7 s / 38.6 s / 41.7 s |
| `hybrid` | 20.8 s / 43.6 s / 48.2 s | 9.6 s / 32.8 s / 38.4 s |
| `hybrid_no_walk` | 16.7 s / 39.0 s / 47.7 s | 9.3 s / 32.8 s / 40.3 s |

Caveats, all of which make (b) a poor measure of the systems' speed:

- **Cached retrieval.** Most answers reused a retrieval already computed for the same question (in Stage 1, or shared
  between Stage 1 and Stage 2 through the runner's cache), so their `latency_ms` holds a retrieval time measured
  elsewhere plus generation. "Generation only" subtracts the cached entry's `retrieval_ms`.
- **Event-loop stalls.** Within each batch of 5, the runner performs retrievals synchronously on the event loop that
  also drives the in-flight `claude -p` calls, so a slow retrieval stalls its siblings' clocks. This inflates the
  generation time of arms with slow retrieval (`vector_filtered`'s cross-encoder most of all). `vector`, whose
  retrieval is near-instant, gives the cleanest generation figure: about 8 s at p50.
- **`claude -p` overhead.** Headless Claude Code adds process start-up and its own request scaffolding compared with a
  direct API call.

## How the run was executed (deviations from a plain `make` run)

- Graph arms ran in parallel, each on a byte-identical copy of the graph file (sha256 `13ab9059…`), because Kuzu
  allows one process per database file.
- Every Stage 1 process was capped at 2 threads (environment variables plus a small launcher that sets Kuzu's
  `max_num_threads` and onnxruntime's intra-op threads; no engine code changed).
- Stage 1 (`standin_ret_<arm>`) and Stage 2 (`<arm>`) share the runner's retrieval cache key but not its directory, so
  entries were copied between the two directories of the same arm. Entries for the same key were checked identical
  except `retrieval_ms` (360/360 for `vector`, 82/82 for `vector_filtered`).
- `selfgraph_stock` Stage 1 was paused to free CPU after 388 questions. The other 1,560 retrievals were computed on
  Google Colab with the runner's own cached retrieve function at the same tag on a clean clone, merged into the
  runner's cache (atomic, never overwriting) and read back by the resumed runner. Each merged block carried its own
  check: 5 already-cached questions plus 3 more recomputed, all identical except `retrieval_ms`.

## Reproduce every number from a clean clone

`rows_v2/` holds the run's per-question rows: one JSON-lines file per arm and split (`<arm>_retrieval.jsonl`, 1,948
rows; `<arm>_test.jsonl`, 360 rows) and `MANIFEST.json` (checksums, judge settings, the exact scorer call behind each
score file). A row has the question id, arm and split, the ranked `passage_ids`, input/output tokens, `latency_ms` and
`cost_usd`; on the test split also the cited passage ids, whether the answer was blank, and the judge's label and 0–10
score; and `retrieval_latency_ms_fair` where the question was in that arm's fair latency sample. **No text**: no answer,
explanation, question, reference answer, judge reason or passage text (the replay refuses any other field).

```sh
git clone https://github.com/Meraj-08/crosshold.git && cd crosshold && make eval
```

With no saved runs in `results/finmultihopqa/<arm>/` (a fresh clone has none), `make eval` replays the rows with the
committed frozen ids, gold passage ids and twin map (`ROWS=1` forces it). It uses the Python standard library only: no
`uv sync`, `data/`, keys, network or model. It re-scores `scores_v2_retrieval.json`, `scores_v2_test.json` and
`scores_v2_test_judged.json` and compares each with the committed file: every metric, interval, paired test, cost and
latency must match exactly, and it ends with `ALL METRICS MATCH THE PUBLISHED SCORES`.

Three fields describe the **original run** and cannot be recomputed from rows, so they are expected to differ on a
replay: `engine` (the commit that scored the original run), `arms.*.answers` (where it read the answers file) and
`arms.*.answers_sha256` (the checksum of that raw answers file, which holds the unpublished generated text). None is a
reported number. The replayed files keep the original values, copied from `rows_v2/MANIFEST.json` (not recomputed), and
add a `replay` block holding what the replay computed for those fields, the replay's commit and the checksum of
`MANIFEST.json`. The comparison skips only that added block. Tools: `evaluation/finmultihopqa/replay_rows.py`,
`export_rows.py` (how the rows were made), tests in `test_replay_rows.py`.

## Files

| File | What |
| --- | --- |
| `scores_v2_retrieval.json`, `report_v2_retrieval.txt` | Scorer output, `retrieval` split (1,948), retrieval only, 5 arms, all breakdowns and paired tests |
| `scores_v2_test.json`, `report_v2_test.txt` | Scorer output, `test` split (360), retrieval + citations + cost + latency, 5 arms |
| `latency_v2.json` | Latency summary: (a) retrieval latency pass with per-arm load, (b) answer latency, tokens and list price |
| `manifests_v2.json` | The runner's manifests: the 5 answer runs (`test`) and the 5 retrieval runs (`retrieval`) |
| `rows_v2/` | Per-question rows (no text) and their manifest, from which `make eval` replays every score file above |
| `scores_v2_test_judged.json`, `report_v2_test_judged.txt` | Scorer output with the judge labels, `test` split (360), 5 arms: accuracy, all breakdowns and paired tests |
| `judge_manifest_v2_test.json` | The judge's manifest: model, transport, prompt hash, seed, reference-file hash, answers hash per arm, 1,527 unique items |

Leak check before publishing: every string of 40+ characters in these files was searched for in the corpus text, and
every benchmark question and every reference answer (8+ characters) was searched for in the files: 0 hits; no passage
ids, no local paths. A control file holding one passage and one question was flagged as expected.
