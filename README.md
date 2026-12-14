# Crosshold

**What connects the companies on your watchlist, traced through their SEC filings.**

Crosshold turns annual reports into a graph on [HydraDB](https://github.com/hydra-db/hydradb) using
[SelfGraph](https://github.com/hydra-db/selfgraph), and answers questions that span companies and years.
Every answer shows the path it took through the graph and the passages it relied on.

Built for Prove It, the HydraDB hackathon, 13 to 15 December 2026.

> **Status: day one.** The FinMultiHopQA slice and the evaluation protocol are frozen and committed.
> No system has been run yet, so there are no results in this repository.

## What it does

An analyst loads a watchlist and asks questions such as:

- Which of these companies hold a stake in the same joint venture?
- Which of them disclose the same financial instrument or fall under the same regulation?
- How did this company describe its segments in fiscal 2022, and how does the 2024 report present the same period?

Crosshold answers with the companies involved, the concept that links them, and the exact passage from each filing.

## How it works

```mermaid
flowchart LR
    A[Filing passages] --> B[SelfGraph extraction]
    B --> C[(HydraDB graph)]
    A --> D[Vector and keyword index]
    Q[Question] --> E[Graph walk]
    Q --> F[Vector search]
    C --> E
    D --> F
    E --> G[Merge within one passage budget]
    F --> G
    G --> H[Answer model]
    H --> I[Answer, graph path, cited passages]
```

Graph retrieval and vector search run side by side over the same passages and merge into one passage budget.
A control arm switches the graph walk off and keeps everything else, so the walk's contribution can be measured on its own.

## How it is measured

Two benchmarks, one engine. Scores are kept separate and each run is published whatever it shows.

| | FinMultiHopQA (primary) | Fin-RATE (second) |
| --- | --- | --- |
| Source | [domyn/FinMultiHopQA](https://huggingface.co/datasets/domyn/FinMultiHopQA), official `test` split | [GGLabYale/Fin-RATE](https://huggingface.co/datasets/GGLabYale/Fin-RATE) |
| Question it answers | Does the graph walk recover a whole chain of evidence? | Does structured retrieval cut wrong-company and wrong-year answers? |
| Corpus | 8 companies, 24 filings, 2,143 passages | Not frozen yet |
| Questions | 2,038 answerable: 90 for tuning, 1,948 reported | Not frozen yet |
| Owner | Meraj | Kamran |
| Results | None yet | None yet |

Five arms run on each benchmark with the same passages, answer model, prompt and passage budget:

| Arm | What it tests |
| --- | --- |
| `vector` | Dense vector search, the required baseline |
| `vector_filtered` | Dense plus keyword search with a company and year filter and a reranker: the strongest fair baseline |
| `selfgraph_stock` | SelfGraph retrieval as shipped |
| `hybrid` | Graph retrieval on HydraDB plus vector search: the main system |
| `hybrid_no_walk` | `hybrid` with the graph walk switched off |

Reported for every arm: Recall@10, MRR, whole-chain recall, answer accuracy from a blind judge, retrieval errors by type,
and cost and latency per question. The full protocol is in [docs/DESIGN.md](docs/DESIGN.md).

### Known limits

- The FinMultiHopQA corpus holds the benchmark's gold passages for eight companies, not whole filings, so retrieval is easier than on full reports.
- Six of those eight companies are energy or utility companies. Results are reported by sector as well as by question type.
- Most questions name the concept that links their evidence, so a tie with the filtered baseline is expected on many of them and will be reported as a tie.
- SelfGraph reads prose, not tables. Tables stay as passage text.

## Repository map

| Path | What is there |
| --- | --- |
| [contracts/](contracts/README.md) | Passage, retrieval and answer formats, arm names, shared evaluation rules |
| [datasets/](datasets/) | One adapter and one frozen slice per benchmark |
| `engine/` | Extraction, graph retrieval, [vector retrieval](engine/vector/README.md), reranker, fusion, answer generation |
| `evaluation/` | Runner, shared metrics, and per-benchmark scoring |
| `backend/`, [`frontend/`](frontend/README.md) | API and the analyst interface |
| `results/` | Saved outputs per benchmark and arm |
| [docs/DESIGN.md](docs/DESIGN.md) | Evaluation protocol, committed before any run |
| [docs/TEAM_PLAN.md](docs/TEAM_PLAN.md) | Ownership, timeline and checkpoints |

Rebuilding the slice, building the vector index, generating answers offline, scoring saved answers, running the API and the
interface are the commands that work so far.

## Set up

Dependencies are managed with [uv](https://docs.astral.sh/uv/) in `pyproject.toml` and `uv.lock`.

```bash
uv sync
```

The `make` targets run through `uv run`, so they use this environment. The lock file holds the `pandas`, `pyarrow` and
`numpy` versions that reproduce the frozen slice byte for byte.

## Reproduce the frozen slice

1. Download `data/test-00000-of-00001.parquet` from the
   [dataset page](https://huggingface.co/datasets/domyn/FinMultiHopQA) to `data/finmultihopqa/test.parquet`.
2. Run:

```bash
make freeze DATASET=finmultihopqa
make questions DATASET=finmultihopqa   # optional: question text for the API
make check DATASET=finmultihopqa
```

`make freeze` writes `data/finmultihopqa/corpus.jsonl` and rewrites the frozen files, which must come out unchanged
(`git status` stays clean). `make check` compares the corpus with the passage contract, the checksums in
[datasets/finmultihopqa/frozen/manifest.json](datasets/finmultihopqa/frozen/manifest.json) and the benchmark text.
`make questions` writes `data/finmultihopqa/questions.jsonl` with the id and text of each frozen question and
nothing else; it is a proposed shared file, described in [backend/README.md](backend/README.md).
If a dependency upgrade ever makes `make freeze` change the frozen files, restore them with
`git checkout datasets/finmultihopqa/frozen` and restore `uv.lock`; do not commit the re-freeze.

## Generate answers

```bash
make answers SPLIT=dev ARM=standin
make test-generation
```

`make answers` writes `results/finmultihopqa/<arm>/answers.jsonl` and a run manifest. By default it asks no model:
the retrieve function and the model are stand-ins, so the path runs offline and its output is not a result. A real
model is called only with `--allow-api-calls` and a spending cap. The prompt, the context rule and a cost estimate
are in [engine/generation/README.md](engine/generation/README.md).

**The five arms on the subscription.** `--transport claude-code` (or `CROSSHOLD_ANSWER_TRANSPORT=claude-code`) sends
the same request through headless `claude -p` on the signed-in Claude subscription instead of the API: no API key is
used and nothing is charged; `--max-usd` then caps list-price-equivalent tokens. Every real arm of a split must use one
model and one transport, and the runner refuses a mix. On the 360 `test` questions (use `SPLIT=dev` for the 90 tuning
questions first), with the graph in `CROSSHOLD_STORE` and the vector index built:

```bash
export CROSSHOLD_STORE=kuzu:$PWD/.cache/graph/finmultihopqa-sub.kuzu   # the graph the three graph arms read
export CROSSHOLD_NAMESPACE=fmqa-sonnet55-full-70ce62d-a71e              # required: the namespace the graph was written under
for arm in vector vector_filtered selfgraph_stock hybrid hybrid_no_walk; do
  case $arm in vector*) module=engine.hybrid.vector_arms ;; *) module=engine.hybrid.arms ;; esac
  make answers SPLIT=test ARM=$arm RUN_ARGS="--retrieve $module:$arm --model claude-sonnet-5-5 \
    --transport claude-code --allow-model-calls --max-usd 20 --concurrency 8"
done
```

A run that stops (usage limit, interruption) is continued by the same command; throttled questions are asked again
then, and declined ones with `--retry-failed` in `RUN_ARGS`. Without `--allow-model-calls` the same command replays the
saved claude-code replies only. Details in [engine/generation/README.md](engine/generation/README.md).

## Score saved answers

```bash
make score SPLIT=dev ARMS="vector hybrid"
make test
```

`make score` reads `results/finmultihopqa/<arm>/answers.jsonl` and reports retrieval, citation, error-type, cost and
latency figures for one population. The scorer itself uses the standard library only. Definitions and options are in
[evaluation/finmultihopqa/README.md](evaluation/finmultihopqa/README.md). Answer accuracy is not judged yet.

## Run the API

```bash
make serve
make test-backend
```

The API serves companies, passages, saved scores and saved answers from disk. `/ask`, `/graph` and `/history` return
placeholder data, marked `"placeholder": true`, by default. `CROSSHOLD_ENGINE=generation` switches `/ask` and `/graph`
to a retrieve function plus answer generation. Routes and example responses are in
[backend/README.md](backend/README.md).

## Build the vector index

```bash
make vector-index        # dense (bge-base-en-v1.5, local, no API call) and BM25 over the corpus, about 10 minutes on CPU, once
make test-vector
```

`engine.vector.search` is the `vector` arm and hybrid's vector list; `engine.vector.search_filtered` is `vector_filtered`
(company and year filter, dense plus BM25, cross-encoder rerank). Details in [engine/vector/README.md](engine/vector/README.md).
`make ingest` builds it too.

## Run the interface

```bash
make serve               # the API
make ui                  # http://localhost:5173
```

Watchlist questions with their graph paths and cited passages, disclosure history by fiscal period, and the benchmark
explorer. To answer with a real retriever and serve `/history` from the vector index:
`CROSSHOLD_ENGINE=generation CROSSHOLD_RETRIEVE=engine.hybrid.vector_arms:vector_filtered CROSSHOLD_HISTORY=vector make serve`.
See [frontend/README.md](frontend/README.md).

## Ingest and evaluate

```bash
make ingest                      # build the graph with the stand-in model, offline, and write a manifest
make eval SPLIT=dev              # recompute scores from saved responses only: no API call is possible
make test-offline                # every offline test suite, then the offline chain
```

| Command | What it does | Can it spend money |
| --- | --- | --- |
| `make ingest` | Checks the corpus against the frozen manifest, builds the graph through the extraction pilot, and builds the vector index (`engine/vector/`, local model) | Only with `REAL_API=1 MAX_USD=N` |
| `make eval` | Reruns every saved run of a split from its saved retrievals and model replies, checks the answers come out byte for byte the same, and scores them | No |
| `make eval-fresh` | Makes every response again with an empty cache of its own, in a new directory, leaving saved runs alone | Yes, for runs that use a real model: it is refused without `REAL_API=1 MAX_USD=N` |

`make eval` takes its settings from the manifest each saved run wrote, so it needs no configuration. Without
`SPLIT` it covers the reported splits (`retrieval`, `test`) that have saved runs. `ARMS="a b"` limits it, and
`JUDGE_MODEL=...` also replays the judge from its saved verdicts.

**Cost and time are reported in two places that are never added together.** `measured` is what the responses
cost and how long they took when they were first made. `replay` is how long the command took to read them back,
which says nothing about the system.

**Credentials and spend for a fresh run.** The answer and extraction models use the Anthropic SDK: sign in with
`ant auth login` or set `ANTHROPIC_API_KEY`. The judge reads `OPENAI_API_KEY`. `MAX_USD` is one hard cap for the
whole command. Before starting, `make eval-fresh` without the two switches prints what the saved answers cost when
they were first made, which is the best estimate of what regenerating them costs; a first-time estimate is in
[engine/generation/README.md](engine/generation/README.md).

Every run writes a manifest beside its output ([engine/manifest.py](engine/manifest.py)): the engine commit, each
prompt in full with its checksum, the model ids, the checksum of every input, the frozen id files, and the settings.
Commands take `DATASET=finmultihopqa`; Fin-RATE has no ingest or evaluation yet.

## Team

- **Meraj** ([@Meraj-08](https://github.com/Meraj-08)): graph retrieval, HydraDB and SelfGraph, FinMultiHopQA.
- **Kamran** ([@MohamedKamran](https://github.com/MohamedKamran)): vector baselines, evaluation runner, Fin-RATE, frontend.

## Licence

The code is MIT licensed; see [LICENSE](LICENSE). The benchmark data is not ours and keeps its own terms.

FinMultiHopQA is CC-BY-NC-4.0. This repository holds question ids and passage ids only;
the passage text is rebuilt locally and is not redistributed here. Fin-RATE is MIT licensed.
