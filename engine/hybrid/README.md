# Graph retrieval arms

Three arms behind the contract signature (contracts section 3):

```python
retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict
# {"passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"}
```

| Import | Arm |
| --- | --- |
| `engine.hybrid.arms:selfgraph_stock` | SelfGraph retrieval as shipped |
| `engine.hybrid.arms:hybrid` | entry nodes + graph walk + vector, fused |
| `engine.hybrid.arms:hybrid_no_walk` | `hybrid` with the walk switched off |

Store: `CROSSHOLD_STORE` (default `hydradb`; `memory` or `kuzu:<path>` offline). Namespace: `CROSSHOLD_NAMESPACE`,
**required** for a real store (`hydradb`, or a Kuzu file whose name does not contain `standin`): a real graph opened
under the wrong namespace returns nothing, silently, so the arms refuse to guess. The real FinMultiHopQA graph is
namespace `fmqa-sonnet55-full-70ce62d-a71e`. Corpus: `data/<dataset>/corpus.jsonl`. Vector list:
`engine.vector.search_filtered` (frozen, below). Other bindings:
`engine.hybrid.arms.make_retriever(arm, store=..., vector=..., corpus_file=...)`.

## Frozen configuration (freeze-fmqa-v2)

| Setting | Value |
| --- | --- |
| Vector list | `engine.vector.search_filtered`: the `vector_filtered` arm's list (company and year filter, dense + BM25, reranker) |
| Fusion | `bridge-insert`: the vector list keeps its members; a graph-reached passage rises at most 5 positions (`lift` 5, `support` any); at most 1 bridge passage the list lacks is inserted (`insert_slots` 1) |
| Other | `vector_k` 50, `rrf_k` 60 (unused by this mode), walk parameters unchanged |
| `hybrid_no_walk` | Identical, with `walk=False` only (`HYBRID_NO_WALK` is derived from `HYBRID` by that one field) |

`HYBRID` in [arms.py](arms.py) holds it, and a test fails if it changes. No retrieval change after the freeze. `freeze-fmqa-v2` is
the `freeze-fmqa-v1` configuration unchanged, re-frozen after the review fixes below.

**Why: dev evidence, tuning questions only (measured at v1, before the review fixes).** On the 90 tuning questions, on the real Sonnet 5.5 graph (namespace
above, 89 of 90 questions reached), Recall@10 / whole chain / MRR at 6,000 tokens, deltas against the filtered list
alone with the paired bootstrap 95% interval (`make hybrid-grid`):

| Setting | Recall@10 | Whole chain | MRR |
| --- | --- | --- | --- |
| `vector_filtered` alone | 0.583 | 0.322 | 0.569 |
| **bridge-insert, 1 slot (frozen)** | −0.002 [−0.028, +0.022] | +0.022 [−0.022, +0.067] | −0.005 |
| rescore, lift 5, bridge | −0.002 [−0.022, +0.019] | +0.011 [−0.022, +0.045] | −0.001 |
| RRF, graph_k 5 | −0.074 (significant) | −0.033 | −0.173 (significant) |
| RRF, graph_k 50 (the previous default) | −0.204 (significant) | −0.144 (significant) | −0.192 (significant) |

Inserting graph candidates by RRF lost significantly at every `graph_k`; bounded fusion ties with the filtered list.
Bridge-insert was chosen over rescore because it is the only mode in which the graph can add a passage the vector list
lacks, so the walk ablation measures something. The dense list was 0.378 Recall@10 and no fusion rescued it. Walk and
no-walk were within noise in every setting. Expected on the test split: a tie with `vector_filtered`, to be reported as
a tie. These are tuning numbers, not results.

## Post-freeze review fixes

Four bugs were found by code review after `freeze-fmqa-v1` and fixed before any official scoring. The provisional
Stage 1 run made under v1 was discarded unscored. The configuration is re-frozen as `freeze-fmqa-v2`: the hybrid
configuration (`HYBRID` in `engine/hybrid/arms.py`) is unchanged, and there is no other retrieval or prompt change.

1. **Token estimate counted table padding.** `estimate_tokens` was `ceil(characters / 4)` on raw text, so runs of spaces
   in wide tables counted and the shared budget dropped passages that fit (one passage, `CVX_10k_2023.pdf|page_46|chunk_2`,
   126,299 characters as a ranked block: 31,575 estimated tokens before, 1,909 after). The estimate now counts each
   whitespace run as one character. The text sent to the model is unchanged (unedited, padding kept). One estimator for
   every arm's budget, generation's context builder and the supplementary Fin-RATE window budget.
2. **Dense top-k was not the true top-k.** `engine.vector` cut the chunk ranking at `4 × k` before collapsing chunks to
   passages, so passages with many chunks (183 have more than four, up to 13) could crowd out the real top `k`. The
   whole ranking is now walked until `k` passages are found. This covered `search`, `search_filtered`'s dense and BM25
   lists and its backfill.
3. **Year filter missed the label one year earlier.** FinMultiHopQA labels a file by the year in its file name, which is
   not always the fiscal year the text discusses; the two can differ by one in either direction (a 10-K for fiscal year
   Y is usually the Y+1 file; Disney's FY2024 10-K is the 2023 file). A year Y named in a question now targets labels
   Y-1, Y and Y+1, restricted to labels present, in the one shared rule (`engine/graph/entry.py:_years`) behind the graph
   arms' preference and `vector_filtered`'s filter.
4. **Benchmarks view marked the worst error rate as best.** The breakdown and headline tables now mark the lowest value
   as best for error, miss and unretrieved-citation rates (one helper in `frontend/src/views/BenchmarksView.tsx`).

Dev only (the 90 tuning questions), real graph and vector index, `top_k` 10, 6,000-token budget, retrieval-only
scoring by `evaluation/finmultihopqa/score.py`; v1 is the code at `freeze-fmqa-v1`, v2 the code with the fixes:

| Arm | Recall@10 v1 → v2 | Whole chain v1 → v2 | MRR v1 → v2 |
| --- | --- | --- | --- |
| `vector` | 0.378 → 0.385 (+0.007) | 0.167 → 0.156 (-0.011) | 0.429 → 0.433 (+0.004) |
| `vector_filtered` | 0.583 → 0.620 (+0.037) | 0.322 → 0.389 (+0.067) | 0.569 → 0.575 (+0.006) |
| `selfgraph_stock` | 0.339 → 0.344 (+0.005) | 0.111 → 0.111 (+0.000) | 0.447 → 0.449 (+0.002) |
| `hybrid` | 0.581 → 0.619 (+0.038) | 0.344 → 0.411 (+0.067) | 0.564 → 0.574 (+0.010) |
| `hybrid_no_walk` | 0.583 → 0.617 (+0.034) | 0.344 → 0.400 (+0.056) | 0.566 → 0.578 (+0.012) |

Tuning numbers, not results. The v1 row for `vector_filtered` and the hybrid deltas reproduce the freeze evidence
above. The dense `vector` arm's whole-chain figure fell by one question (0.167 → 0.156); attribution on dev puts all
of its change on fix 1 (fix 2 alone left the dense arm unchanged at `k` 50). Nothing was tuned in response.

## What each arm does

**selfgraph_stock.** `graph.retrieve(question, budget_tokens=token_budget)`, everything else at
SelfGraph 0.3.0's defaults (level `balanced`: BM25 seeds, BFS, depth 3, 20 seeds, 200 nodes, no
rerank), on the same graph and namespace. Its passage records, in its order, are mapped from chunk
ids to benchmark passage ids; then the shared budget rule. `graph_paths`: relations SelfGraph put
in its context whose evidence is a returned passage, one hop each.

**hybrid.**
1. Entry nodes from the question text (`engine/graph/entry.py`): our companies by name, alias or
   ticker; any other entity by idf-weighted name overlap; years (Y targets labels FY Y-1, FY Y and FY Y+1:
   file-name labels and fiscal years can differ by one either way);
   intent words that point at relation types.
2. Graph candidates (`engine/graph/walk.py`), all through SelfGraph store calls:
   level 0, passages mentioning entry concepts and evidence of relations between entry nodes;
   then the walk, up to 2 hops from entry nodes to nodes the question does not name, ordered by
   relevance, bounded per node and per hop, with bridge nodes (reached from two entries) doubled.
   Company and year named in the question are a preference (x0.5, x0.7), never a filter.
3. Vector candidates: top 50 from `engine.vector.search`.
4. Reciprocal rank fusion (k = 60) of the top 50 graph and top 50 vector passages.
5. Shared budget rule.

**hybrid_no_walk.** The same with `WalkParams.walk = False`: same entry nodes, same level-0 facts,
same vector list, fusion and budget. Only steps c and d of the walk are skipped. `HYBRID_NO_WALK`
is `HYBRID` with that one field replaced; a test checks nothing else differs and that the two
arms give identical output when the walk finds nothing.

## Shared rules (all three arms)

- **Text**: generation header and original passage with outer whitespace stripped. Table padding is preserved.
- **Tokens**: sum of `ceil(characters / 4)` per passage, each run of whitespace counted as one character (`estimate_tokens` in
  `engine/generation/context.py`, the same estimator generation uses), including the rank label, header and two preceding
  newlines after the first passage. The text sent keeps its padding; only the estimate collapses it. The provisional default is 6,000.
- **Budget**: best first; take a passage if fewer than `top_k` are taken and it fits in what is
  left of `token_budget`; otherwise skip it and try the next. Passages are never cut.
- **passage_ids**: benchmark ids; pieces (`<passage_id>#n`) map back to their passage.
- **graph_paths**: for each returned passage, its strongest supporting path, cut to the longest
  tail whose every hop cites a returned passage. Hops: `{from, relation, to, passage_id}`.
- **retrieval_ms**: the per-question work (entry nodes, store calls, vector search, fusion,
  budget). One-time setup (opening the store, loading corpus and entity catalog) is not included.

## Vector interface (for Kamran, engine/vector/)

```python
engine.vector.search(query: str, dataset: str, k: int) -> list[tuple[str, float]]
```

Up to `k` `(id, score)` pairs, best first; `id` is a passage_id or a piece id `<passage_id>#n`;
question text only, no filters; synchronous. Until it exists, the hybrid arms raise a clear error.
`engine/hybrid/standin_vector.py` is a lexical BM25 **stand-in** for offline runs and tests; the arm
factory refuses it unless `allow_stand_in=True`, and offline output goes to `.cache/`, not `results/`.

## Commands

```bash
make test-retrieval      # offline tests
make graph-standin       # stand-in graph of the whole corpus (no network), .cache/graph/
make retrieve-offline    # all three arms on the 90 tuning questions over that graph
```


## Offline generation handoff

Use a fresh root containing the dev IDs, dev-only questions and the corpus used
to build the Kuzu graph. The runner accepts the actual retrieval functions.
Its default answer client uses a fake transport.

```python
from pathlib import Path
from engine.generation.run import run
from engine.hybrid.offline import offline_retrievers

root = Path("scratch")
dataset = "finmultihopqa"
corpus = root / "data" / dataset / "corpus.jsonl"
methods = offline_retrievers(f"kuzu:{root}/graph.kuzu", dataset, str(corpus))
for arm, retrieve in methods.items():
    run(root=root, dataset=dataset, split="dev", arm=arm, retrieve=retrieve)
```

The arm names are `standin_selfgraph_stock`, `standin_hybrid` and
`standin_hybrid_no_walk`. Their manifests record the stand-in status. The
standalone retrieval command writes to `.cache/retrieval/offline/<dataset>/`
by default. Pass `--corpus` for a sample graph. Use a separate root for each
graph build to keep prior results and caches available.

## Local dev integration check

Run `make test-offline-chain` from the repository root with the locked dependencies
available locally and `data/finmultihopqa/{corpus.jsonl,test.parquet}` in place.
Use `make test-offline-chain FULL=1` for the entire corpus. Both commands use
only the 90 dev questions. The default regenerates the seeded 50-passage sample
in a temporary directory and checks the corpus hash against the frozen manifest.

The check builds a temporary SelfGraph graph in Kuzu, runs all three retrieval
callables, and verifies that generation sees every selected passage intact.
It uses offline extraction, lexical vectors, fake answer transport and an offline
judge. It checks all 270 exported records and backend readback, then removes
the temporary directory. These runs measure pipeline behavior only.

## The vector baseline arms

`vector` and `vector_filtered` are Kamran's arms. [vector_arms.py](vector_arms.py) holds no retrieval logic: it
turns the ranked list his search returns into the contract's retrieval result, so the two arms go through the same
runner, scorer and backend as the graph arms.

| Arm | Importable as | Calls |
| --- | --- | --- |
| `vector` | `engine.hybrid.vector_arms:vector` | `engine.vector.search(query, dataset, k)` |
| `vector_filtered` | `engine.hybrid.vector_arms:vector_filtered` | `engine.vector.search_filtered(query, dataset, k)` |

Both functions return `[(id, score), ...]`, best first, where `id` is a passage id or a piece id. The adapter maps
pieces to passages, drops ids outside the corpus, applies the shared budget rule up to `top_k` and returns no graph
paths. It asks for 50 candidates, the number hybrid takes from the same search.

`search_filtered` is an assumed name: nothing has fixed the filtered arm's entry point yet. To bind another function
without touching code, set `CROSSHOLD_VECTOR_FILTERED=module:function` (or `CROSSHOLD_VECTOR` for the dense arm).

```bash
uv run python -m engine.generation.run --split dev --arm vector --retrieve engine.hybrid.vector_arms:vector \
    --model <id> --allow-api-calls --max-usd 5
```

Until `engine/vector/` exists that command stops with a message naming the missing function.
`offline_vector_retrievers()` binds the lexical stand-in under the names `standin_vector` and
`standin_vector_filtered` to check the path; both use the same stand-in, so they differ in name only and their
output is not a result.

## Fusion modes and the dev grid

`HybridConfig.fusion` chooses how hybrid combines its vector list with the graph ([fusion.py](fusion.py)).
`"rrf"` is the default and is what both hybrid arms run; the other two are options under test on the tuning
questions.

| Mode | What the graph may do |
| --- | --- |
| `rrf` | Equal-weight reciprocal rank fusion of the top `graph_k` graph candidates and the vector list. Graph candidates the vector list lacks are inserted. |
| `rescore` | Only reorder the vector list. A passage the graph reaches rises by at most `lift` positions, scaled by its graph score over the question's best. `support="bridge"` lifts only bridge passages. Nothing is ever inserted. |
| `bridge-insert` | `rescore`, plus at most `insert_slots` bridge passages not already in the top `top_k`, placed at position `top_k - insert_slots`. |

A bridge passage is one the graph reached from two or more distinct entry entities. The walk records them as
`Candidate.roots`; this does not change any graph score.

### The grid

```bash
make hybrid-grid GRID_STORE=kuzu:.cache/graph/finmultihopqa-sub.kuzu      # the real graph, where it exists
make hybrid-grid                                                          # the stand-in graph (STANDIN_GRAPH)
```

[grid.py](grid.py) runs the 90 tuning questions only and reads no other question. For each, it computes the
graph candidates (walk on and off) and three vector lists (dense, filtered, BM25) once, then re-fuses them for
every setting: RRF at `graph_k` 5 and 50, `rescore` at lift 2, 5 and 10 with `any` or `bridge` support, and
`bridge-insert` with 1 to 3 slots. Each setting is scored retrieval-only and paired against the same vector list
alone, with the scorer's paired bootstrap. It writes `grid.md` and `grid.json` under `.cache/grid/<graph name>/`
and nothing under `results/`. A graph whose path contains `standin` is labelled a stand-in: those numbers check
the pipeline and say nothing about the real graph.
