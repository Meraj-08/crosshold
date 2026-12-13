"""The one thing hybrid needs from Kamran's vector index (engine/vector/).

    engine.vector.search(query: str, dataset: str, k: int) -> list[tuple[str, float]]

- Returns up to k (id, score) pairs, best first. Scores are only used for order.
- id is a benchmark passage_id, or a piece id "<passage_id>#<n>" from
  engine/extraction/prepare.py; hybrid maps pieces back to passage ids and keeps the best rank.
- It gets the question text only, like retrieve(). No filters: hybrid applies its own company and
  year preference on the graph side, so the vector list stays the plain dense baseline.
- Synchronous. It may be called from a worker thread.
"""
from __future__ import annotations

from collections.abc import Callable

from engine.extraction.prepare import passage_of

VectorSearch = Callable[[str, str, int], list[tuple[str, float]]]


def default_vector() -> VectorSearch:
    try:
        from engine.vector import search  # Kamran's module
    except ImportError as exc:
        raise RuntimeError(
            "hybrid arms need engine.vector.search(query, dataset, k) from engine/vector/ (not available yet). "
            "Offline, use engine.hybrid.offline, which binds a lexical stand-in that is not an arm."
        ) from exc
    return search


def is_stand_in(vector: object) -> bool:
    return bool(getattr(vector, "is_stand_in", False))


def ranked_passages(vector: VectorSearch, query: str, dataset: str, k: int) -> list[str]:
    out: list[str] = []
    for vid, _score in vector(query, dataset, k):
        pid = passage_of(str(vid))
        if pid not in out:
            out.append(pid)
    return out
