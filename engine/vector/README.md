# Vector retrieval and the two baseline arms

```python
engine.vector.search(query, dataset, k)            # -> [(passage_id, score), ...] best first: `vector`, and hybrid's vector list
engine.vector.search_filtered(query, dataset, k)   # -> the same shape: `vector_filtered`
engine.vector.build(dataset)                        # embed the corpus; make vector-index, make ingest
engine.vector.resolve(question, dataset)            # the companies and fiscal-year labels the filter would use
```

The arms themselves are `engine.hybrid.vector_arms:vector` and `:vector_filtered`, which apply the shared budget rule to these lists.

## Index

| | |
| --- | --- |
| Text | The shared header line plus an exact slice of the original passage text. Passages are cut by the shared splitting rule (`engine/extraction/prepare.py`) at 1,600 effective characters, then any chunk over the embedding model's 512-token window (counted with the model's own tokenizer, header and special tokens included) is cut again at a smaller budget until it fits, so no chunk is truncated. Number-heavy tables need this: at 1,600 characters alone, 465 of 4,498 chunks ran past 512 tokens (up to 1,621). 5,053 chunks for the 2,143 FinMultiHopQA passages, the longest 512 tokens. `meta.json` records the limit and the longest chunk. |
| Dense | `BAAI/bge-base-en-v1.5` (768 dimensions) through fastembed: ONNX, on CPU, no API call, no spend. Queries get the model's retrieval instruction. Cosine similarity. |
| Keyword | BM25 (k1 1.2, b 0.75) over the same chunks, with the engine's shared tokenizer. |
| Passage score | The best chunk's. Results are benchmark passage ids. |
| Storage | `.cache/vector/<dataset>/<model>/`, with the corpus checksum in `meta.json`. A changed corpus rebuilds the index; it is never used stale. |
| Build | About 10 minutes on a laptop CPU, once. Built on first use if missing. |

`CROSSHOLD_EMBED_MODEL` and `CROSSHOLD_RERANK_MODEL` select other fastembed models. The contract requires one embedding model for every
arm that uses one, so change it only before a reported run, for all arms.

## `vector`: the required baseline

Dense search over every chunk. No filter, no keyword signal, no reranker.

## `vector_filtered`: the strongest fair non-graph baseline

1. **Resolve** the companies and years the question names, with the graph arms' own rules (`engine/graph/entry.py`): the eight companies
   by name, alias or ticker; a year Y targets fiscal-year labels FY Y-1, FY Y and FY Y+1, because the benchmark labels a 10-K by
   the year in its file name, which can differ from the fiscal year the text discusses by one in either direction (a 10-K for
   fiscal year Y is usually the Y+1 file; Disney's FY2024 10-K is the 2023 file); a range includes the years between. The question text is the only input.
2. **Filter** to chunks of those companies and labels. With no company named, every company; with no year, every year. This is a hard
   filter on purpose: the arm measures whether metadata filtering alone solves the task.
3. **Fuse** dense top 100 and BM25 top 100 inside the filter by reciprocal rank fusion (k = 60), per passage.
4. **Rerank** the top 15 with the `BAAI/bge-reranker-base` cross-encoder, on each passage's best chunk. Then the rest of the fused list.
5. **Fill** from unfiltered dense search if the filter leaves fewer than k passages.

Scores returned are `1 / (1 + rank)`; only the order means anything.

## Commands

```bash
make vector-index        # build the index for DATASET
make test-vector         # offline tests with a fake embedder: no model download
```
