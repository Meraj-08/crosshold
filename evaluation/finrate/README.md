# Fin-RATE scoring — SUPPLEMENTARY

There is no designated official test split. See the [company-first population](../../datasets/finrate/README.md).
Use `make finrate-smoke` for the offline DR-QA pipeline. To rescore its held-out records locally:

```sh
make score DATASET=finrate SPLIT=test ARMS=standin_supplementary_dr_test
make score DATASET=finrate SPLIT=dev ARMS=standin_supplementary_dr_dev SCORE_ARGS=--dr-only
```

Stand-in scores are diagnostics only. Keep dev out of reported runs. Each arm's
`results/finrate/<arm>/answers.jsonl` must contain only records for the requested split
and dataset. Missing questions count as misses. Cost and latency use present records.
Do not mix stand-ins with benchmark arms.

For two or more arms, pass space-separated names in `ARMS`. Comparisons use identical
ordered IDs and the shared 2,000-replicate paired bootstrap for 95% intervals on differences.
Overall and per-task summaries include strict section Recall@10, complete-chain recall@10,
MRR@10, citation metrics, cost and latency. When `data/finrate/corpus.jsonl` is built (and matches the freeze), they also include wrong-company and wrong-filing shares of the context and of the citations (`context_wrong_company`, `context_wrong_filing`, `cited_wrong_company`, `cited_wrong_filing`; lower is better). FinMultiHopQA filing-name diagnostics and
twin substitutions do not apply. The scorer checks frozen hashes and never calls a model.
Optional `SCORE_ARGS="--labels <directory>"` reads precomputed shared-format
`<directory>/<arm>/<split>.json` verdicts bound to the answers by hash. Without them
there is no answer accuracy claim. A single judge is not comparable to the paper's ensemble.

## SUPPLEMENTARY windowing v1

The opt-in version is `finrate-bm25-v1`. Use the project environment and the pinned
[Fin-RATE data](../../datasets/finrate/README.md). The following commands are offline.
Build the Kuzu stand-in graph once, then run the two lexical vector adapters, stock
SelfGraph and the two hybrid adapters. The two vector adapters have the same stand-in
backend. These outputs test the pipeline and cannot rank the real systems.

```sh
make finrate-window-graph
make finrate-window-smoke
make score DATASET=finrate SPLIT=retrieval ARMS="standin_vector standin_hybrid" SCORE_ARGS="--window-version finrate-bm25-v1"
```

The smoke command runs the 39 dev and 747 held-out questions separately. For an
individual group use `python -I evaluation/finrate/window_smoke.py --group vectors`
or `--group graph`. Reruns resume from disk. Timings of resumed runs exclude
already completed requests. Use the saved scorer on each split separately.
The local DR-only test subset is already included in retrieval.

* The five factories accept `window_version=VERSION` from
  `engine.hybrid.finrate_windows`. Pass that callable to `engine.generation.run.run`.
  No version means the existing whole-passage behavior. Other datasets reject this version.
* Each arm ranks parent sections as before. Stock SelfGraph retains its own upstream
  context limit. Before the common final budget, take one best span per unique parent
  in rank order. Index up to 2,000 Unicode characters per span with 240 characters
  of overlap. For a nonfinal cut, take the last paragraph break, else newline,
  else space in the last 400 characters, else cut at the limit.
* BM25 is local to one parent (k1 1.2, b 0.75). Use the shared lexical tokenizer,
  stopword removal, distinct query terms and full document term frequencies. Earliest
  start wins ties. No question ID, task, reference answer, gold mapping, graph fact
  or arm-specific score participates in choosing the span.
* Charge the rendered header, rank, separators and text using the shared estimate
  of four characters per token. Skip spans that do not fit. The 6,000-token limit
  is an estimate. No table cells or units are rewritten. Cuts can separate a table
  from its units, and the source does not supply span-level gold labels.
* Store ordered parent IDs in `passage_ids` and `citations`. The matching
  `window_ids` and `citation_window_ids` have form `doc_000001@start:end` with
  zero-based, end-exclusive offsets in original text. The generator resolves and
  validates those slices against the corpus. Graph paths and retrieval metrics
  remain parent-level. A parent hit does not prove the window contains the fact.
* Results are under `results/finrate/<version>/<split>/<arm>/`. The cache root
  includes the version and corpus SHA-256 before the usual dataset-specific paths.
  FinMultiHopQA and unwindowed runs keep their previous paths.

Real runs require Meraj's separate approval, a complete real Fin-RATE graph and
vector/reranking indexes, a decision on the missing fiscal-year labels, and
approved extraction, answer and judge transports. Neither make target enables live calls.

## Cross-family check of the paper comparison

Use Python 3.12+ and a private directory mirroring these paths relative to `results/finrate/`.

```text
finrate-bm25-v1/retrieval/hybrid/answers.jsonl
finrate-bm25-v1/retrieval/vector_filtered/answers.jsonl
finrate-bm25-v1/retrieval/vector/answers.jsonl
paper_baselines/retrieval/answers/paper_rag.jsonl
paper_baselines/retrieval/answers/paper_rag_bm25.jsonl
```

Use the original PR #19 UTF-8 JSONL files. Each row needs a unique string `question_id`
and a string `answer`. Optional `arm` and `model` must match the path and `claude-sonnet-5-5`.
Other fields are ignored. Supply all 200 BM25+R IDs for every arm or the original longer
files. The evaluator reads questions, gold and key points locally from checksum-pinned
`data/finrate/raw/qa/{DR-QA,EC-QA,LT-QA}.json`.

```sh
# Cache-only replay. A missing entry stops the run.
python3 -I evaluation/finrate/rejudge_codex.py /path/to/finrate
```

Only for an authorized live run, set `CROSSHOLD_JUDGE_TRANSPORT=codex` and append
`--live`. Use `--workers 1` (default) through 4. Codex uses ChatGPT login and
`gpt-5.6-luna`. A quota or rate limit stops new batches. Resume with the same command.
Keep the cache under `.cache/finrate-paper/rejudge/` private as replies may quote gold.

The script draws 100 IDs with Python's Random(20261213) from the original 200 in
paper sample hash order and saves the IDs before any calls. Identical rendered
prompts share a verdict. As in PR #19, blanks count as FAILURE. Missing sampled
records abort before judging. An invalid verdict label stops the run immediately.
An inconsistent key-point summary or invalid primary error group or subtype gets
one identical re-ask. A second invalid response stops the run with one exception.
If both replies say FAILURE, mark every key point missing and report primary
group NONE, retain FAILURE for accuracy only and mark the error tag UNTAGGED.
Count each affected question and arm separately, stopping above five
in total. The private cache report `untagged.json` records each affected ID, arm,
label and both raw replies. Only per-arm counts enter the public summary.

Only complete runs produce `results/finrate/paper_comparison_retrieval_codex.json`.
Compare `accuracy.sample` overall and by task. Accuracy and Wilson intervals are
percentages. The four `paired` keys give the subtraction order and differences in
fractions, with 2,000 paired bootstrap resamples. Compare judges on the same 100
IDs before attributing differences to the judge. This single-judge check cannot
reproduce the paper's ensemble.
