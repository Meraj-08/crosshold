# Benchmark harness

## Replay the FinMultiHopQA scores

With Git, Make and Python 3 installed, run this from the parent directory of a new checkout.

```sh
git clone https://github.com/Meraj-08/crosshold.git && cd crosshold && make eval
```

After cloning, the replay runs offline using the Python standard library. It checks the [committed rows](../results/finmultihopqa/rows_v2/) against the frozen question and gold passage IDs for five systems. It recomputes retrieval on 1,948 questions and answer metrics on 360 using saved judge scores. It compares all three score files, including intervals, paired tests, costs and recorded latency. Success ends with `ALL METRICS MATCH THE PUBLISHED SCORES`.

Use the current checkout for replay. The [freeze-fmqa-v2 tag](https://github.com/Meraj-08/crosshold/tree/freeze-fmqa-v2) (`6193ce5`) identifies the system used for scoring. The replay files were added later.

## Harness directory

| Benchmark | Evaluation code | Frozen inputs | Results and run instructions |
| --- | --- | --- | --- |
| FinMultiHopQA · official test split | [Runner and scorer](../evaluation/finmultihopqa/) · [Replay](../evaluation/finmultihopqa/replay_rows.py) | [IDs and manifest](../datasets/finmultihopqa/frozen/) | [FinMultiHopQA results](../results/finmultihopqa/) |
| Fin-RATE · supplementary | [Window runner and scorer](../evaluation/finrate/) | [IDs and manifest](../datasets/finrate/frozen/) | [Fin-RATE results](../results/finrate/) |

## [Makefile](../Makefile) targets

- `make eval ROWS=1` forces the committed FinMultiHopQA replay when local answers exist. Plain `make eval` prefers those saved runs.
- To rebuild from the [FinMultiHopQA test Parquet](https://huggingface.co/datasets/domyn/FinMultiHopQA), follow the [setup instructions](../README.md#reproduce) for `make setup`, `make freeze`, `make check` and `make vector-index`.
- `make ingest` builds the graph. `make eval-fresh` regenerates responses from saved settings. Real model calls require credentials, `REAL_API=1` and a positive `MAX_USD` cap and incur charges.

### Fin-RATE offline smoke test

Install the project environment and place the four raw files as described in the [Fin-RATE adapter guide](../datasets/finrate/README.md). On a fresh checkout, run these commands in order from the repository root.

```sh
make freeze DATASET=finrate
make check DATASET=finrate
make finrate-window-graph
make finrate-window-smoke
```

The graph step builds the local Kuzu stand-in graph and its completion report. It refuses to overwrite an existing graph. To repeat the five-system check with the same complete graph and report, run just `make finrate-window-smoke`.

## Licence

The code uses the [MIT licence](../LICENSE). FinMultiHopQA is CC BY-NC. The replay rows omit questions, passages, reference answers and model responses. [Fin-RATE](https://huggingface.co/datasets/GGLabYale/Fin-RATE) retains its own dataset terms.
