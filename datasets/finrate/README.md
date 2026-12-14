# Fin-RATE — SUPPLEMENTARY

The [release](https://huggingface.co/datasets/GGLabYale/Fin-RATE/tree/284b1b4f6cd1e58574f1f1d17c29b35c6aa72cce)
and [paper](https://arxiv.org/abs/2602.07294) give three tasks with no designated official test split.
All populations here are local. Keep scores separate from FinMultiHopQA.

## Reproduction

Place four files from the revision linked above under an empty ignored
`data/finrate/raw/`, preserving paths `corpus/corpus.zip` and
`qa/{DR,EC,LT}-QA.json`. Never execute code from the release. The adapter
checks all four SHA-256 values before opening the single JSONL member in place.
With the project environment installed, run from the repository root.

```sh
make freeze DATASET=finrate
make check DATASET=finrate
make test DATASET=finrate
make finrate-smoke
```

These targets use isolated Python. Freeze rebuilds the committed ID files and manifest
and writes ignored corpus and question JSONL. Check rebuilds in memory and compares every byte.
`make questions DATASET=finrate` regenerates only question text and IDs after validating the freeze.
No answers, key points or gold links enter that file. Only evaluators may use gold links.

## Selection and source semantics

First retain every filing for refiners PSX and VLO and apparel firms FIGS, RL and VFC.
That gives 187 ticker/date/form groups and 1,863 sections, including 1,502 never cited.
Keep every question with all cited IDs in the corpus. No balancing or question subsampling.
Rank IDs within task by SHA-256 of UTF-8 `20261214:<q_id>`, taking the first 5%
(rounded half up) for development before tuning.

| Task | Covered | Dev only | Held out |
|---|---:|---:|---:|
| DR-QA | 257 | 13 | 244 |
| EC-QA | 148 | 7 | 141 |
| LT-QA | 381 | 19 | 362 |

`retrieval` is the 747 held-out questions. The local `test` subset is its 244 DR questions.
The stand-in runs DR dev and test separately with the same full corpus, lexical stand-in
retrieval, shared generation and [offline scoring](../../evaluation/finrate/README.md).
Its outputs under `results/finrate/standin_supplementary_dr_*/` are pipeline checks only.
The smoke cache lives in `.cache/finrate-smoke/` with dataset-specific retrieval and generation subdirectories.

The source `_id` becomes `passage_id`. The full title (including section suffix) becomes
`section`. Titles can repeat. Preserve the title's form token and filing date exactly.
Fiscal year and URL have no reliable structured source and remain null. Never substitute the
publication year for a fiscal period. Text retains all whitespace, Markdown tables, units and
blank header cells. Some headers are inside the table body. Graph extraction's prose view
omits table lines. This release has no guaranteed cell alignment.

The current whole-section 6,000-token retrieval rule can exclude required sections in
122/148 EC and 316/381 LT questions. Do not interpret these as fair long-section runs.
All DR evidence sections individually fit. No real extraction is part of this check.
