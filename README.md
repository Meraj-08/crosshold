# Crosshold

What connects the companies on your watchlist, traced through their SEC filings.
Built for Prove It, the HydraDB hackathon (13 to 15 December 2026), on
[HydraDB](https://github.com/hydra-db/hydradb) and [SelfGraph](https://github.com/hydra-db/selfgraph).

**Status: day one. The FinMultiHopQA slice is frozen. No system has been run and there are no results yet.**

## What it is

An analyst loads a watchlist of companies and sees which of them share a financial
metric, joint-venture stake, instrument, regulation or risk, with the exact sentence
from each filing. A second view tracks one company across fiscal 2022 to 2024.
Every answer shows its path through the graph and its source passages.

## How it is measured

- **Primary benchmark:** [FinMultiHopQA](https://huggingface.co/datasets/domyn/FinMultiHopQA), official `test` split.
- **Second benchmark:** [Fin-RATE](https://huggingface.co/datasets/GGLabYale/Fin-RATE), run by the same engine. Its slice is not frozen yet.
- **Corpus:** eight companies chosen by a fixed rule, 24 filings, 2,143 passages.
- **Questions:** all 2,038 test questions those companies can answer. 90 are for tuning and never reported; 1,948 are reported.
- **Compared against:** vector search, and vector search with a company and year filter, using the same passages, answer model and passage budget.

The full protocol was committed before any model ran: [docs/DESIGN.md](docs/DESIGN.md).
The frozen ids and checksums are in [datasets/finmultihopqa/frozen/](datasets/finmultihopqa/frozen/).
Interfaces are in [contracts/](contracts/README.md) and the team plan in [docs/TEAM_PLAN.md](docs/TEAM_PLAN.md).

## Rebuild the frozen slice

Download `data/test-00000-of-00001.parquet` from the dataset page to `data/finmultihopqa/test.parquet`, then:

```bash
make freeze DATASET=finmultihopqa
```

The output must match the checksums in `datasets/finmultihopqa/frozen/manifest.json`. Needs `pandas` and `pyarrow`.

## Licence

The code is MIT licensed; see [LICENSE](LICENSE). The benchmark data is not ours and keeps its own terms.

FinMultiHopQA is CC-BY-NC-4.0. This repository holds question ids and passage ids only;
the passage text is rebuilt locally and is not redistributed here.
