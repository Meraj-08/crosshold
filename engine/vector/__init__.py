"""Vector retrieval: the two baseline arms' search functions and the index build.

    search(query, dataset, k)           -> [(passage_id, score), ...] best first      the `vector` arm, and hybrid's vector list
    search_filtered(query, dataset, k)  -> the same shape                              the `vector_filtered` arm
    build(dataset)                      -> index meta                                  make vector-index / make ingest
    existing(dataset)                   -> meta of the current index, never embeds     make ingest after make vector-index

Both functions get the question text only (contracts section 3) and return benchmark passage ids,
each passage scored by its best chunk. engine/hybrid/vector_arms.py turns the list into a retrieval
result with the shared budget rule; nothing here applies a token budget.

search: dense only. Cosine similarity between the query and every chunk (index.py), no filter, no
keyword signal, no reranker. The required baseline.

search_filtered: the strongest fair non-graph baseline.
  1. Resolve companies and years named in the question with the same rules the graph arms use
     (engine.graph.entry): our eight companies by name, alias or ticker; a year Y targets fiscal-year
     labels FY Y-1, FY Y and FY Y+1 (a file is labelled by the year in its name, which can differ from
     the fiscal year the text discusses by one in either direction), a range includes the years
     between. Only labels present in the corpus are kept.
  2. FILTER: only chunks of a resolved company and a resolved label compete. No company named: every
     company. No year named: every year. Unlike hybrid's preference, this is a hard filter: the arm
     exists to measure whether metadata filtering alone solves the task.
  3. Dense top FUSE_K chunks and BM25 top FUSE_K chunks inside the filter, reciprocal rank fusion
     (k = 60) at passage level, each passage at its best rank in each list.
  4. The top RERANK_N (15) fused passages are reranked by the cross-encoder (engine/reranker) on the
     passage's best-ranked chunk. Reranked passages come first, then the rest of the fused list.
  5. If the filter leaves fewer than k passages, the list is filled from unfiltered dense search,
     so a wrong resolution can cost ranks but never returns an empty context.
  Scores returned are 1 / (1 + rank): the stages' scores are not comparable, only the order is.

resolve(question, dataset) is exposed for the frontend and tests; it never sees gold data.
"""
from __future__ import annotations

import numpy as np

from engine.graph.entry import _anchor_companies, _years  # shared resolution rules, same as the graph arms
from engine.reranker import RERANK_MODEL, rerank

from .index import EMBED_MODEL, VectorIndex, build, existing, load

FUSE_K = 100
RRF_K = 60
# Tuned on the 90 dev questions only (Recall@10 under the 6,000-token budget, bge-reranker-base): reranking the
# top 5/10/15/20/25/30/50/80 fused passages gave 0.544/0.585/0.613/0.598/0.583/0.581/0.548/0.539. The cross-encoder
# helps at the top of the list and hurts further down, where the fused order is the better signal.
RERANK_N = 15

__all__ = ["search", "search_filtered", "build", "existing", "resolve", "EMBED_MODEL", "RERANK_MODEL"]


def _best_per_passage(index: VectorIndex, order: np.ndarray, limit: int) -> list[tuple[str, int]]:
    """(passage_id, chunk index) for each passage at its best-ranked chunk, in rank order, up to limit."""
    seen: dict[str, int] = {}
    for i in order:
        pid = index.chunks[int(i)].passage_id
        if pid not in seen:
            seen[pid] = int(i)
            if len(seen) >= limit:
                break
    return list(seen.items())


def _top(scores: np.ndarray, mask: np.ndarray | None, limit: int) -> np.ndarray:
    """Chunk indices by descending score (ties by index), restricted to mask, positives only for BM25."""
    idx = np.flatnonzero(mask) if mask is not None else np.arange(len(scores))
    if idx.size == 0:
        return idx
    order = idx[np.lexsort((idx, -scores[idx]))]
    return order[: max(limit * 4, limit)]  # several chunks per passage: take enough to fill `limit` passages


def search(query: str, dataset: str, k: int) -> list[tuple[str, float]]:
    index = load(dataset)
    scores = index.dense_scores(query)
    order = _top(scores, None, k)
    return [(pid, float(scores[i])) for pid, i in _best_per_passage(index, order, k)]


def resolve(question: str, dataset: str) -> dict:
    """Companies and fiscal-year labels the question names, as the filter uses them."""
    index = load(dataset)
    companies = [t for t in _anchor_companies(question) if t in set(index.passage_company.values())]
    years, labels = _years(question, set(index.fiscal_years))
    return {"companies": companies, "years": years, "fiscal_year_labels": labels}


def search_filtered(query: str, dataset: str, k: int) -> list[tuple[str, float]]:
    index = load(dataset)
    found = resolve(query, dataset)
    mask = index.chunk_mask(found["companies"], found["fiscal_year_labels"])
    if not mask.any():
        mask = None

    dense = index.dense_scores(query)
    keyword = index.bm25.scores(query)
    if mask is not None:
        keyword_mask = mask & (keyword > 0)
    else:
        keyword_mask = keyword > 0
    dense_list = _best_per_passage(index, _top(dense, mask, FUSE_K), FUSE_K)
    keyword_list = _best_per_passage(index, _top(keyword, keyword_mask, FUSE_K), FUSE_K)

    fused: dict[str, float] = {}
    best_chunk: dict[str, tuple[int, int]] = {}  # passage -> (best rank seen, chunk index)
    for ranked in (dense_list, keyword_list):
        for rank, (pid, i) in enumerate(ranked):
            fused[pid] = fused.get(pid, 0.0) + 1.0 / (RRF_K + rank + 1)
            if pid not in best_chunk or rank < best_chunk[pid][0]:
                best_chunk[pid] = (rank, i)
    fused_order = sorted(fused, key=lambda p: (-fused[p], p))

    head = fused_order[:RERANK_N]
    scores = rerank(query, [index.chunks[best_chunk[p][1]].text for p in head])
    reranked = [p for _, p in sorted(zip(scores, head), key=lambda s: (-s[0], s[1]))]
    order = reranked + fused_order[RERANK_N:]

    if len(order) < k:  # the filter left too few: fill from unfiltered dense search
        have = set(order)
        order += [p for p, _ in search(query, dataset, k) if p not in have]
    return [(pid, 1.0 / (1 + rank)) for rank, pid in enumerate(order[:k])]
