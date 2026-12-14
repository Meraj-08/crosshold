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
