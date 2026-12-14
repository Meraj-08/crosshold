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
MRR@10, citation metrics, cost and latency. FinMultiHopQA filing-name diagnostics and
twin substitutions do not apply. The scorer checks frozen hashes and never calls a model.
Optional `SCORE_ARGS="--labels <directory>"` reads precomputed shared-format
`<directory>/<arm>/<split>.json` verdicts bound to the answers by hash. Without them
there is no answer accuracy claim. A single judge is not comparable to the paper's ensemble.
