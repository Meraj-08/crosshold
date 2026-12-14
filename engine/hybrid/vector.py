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


VECTOR_SOURCES = {"filtered": "search_filtered", "dense": "search"}  # HybridConfig.vector_source -> engine.vector function


def default_vector(source: str = "filtered") -> VectorSearch:
    """The engine.vector search hybrid's vector list comes from. Frozen as "filtered" (search_filtered)."""
    if source not in VECTOR_SOURCES:
        raise ValueError(f"vector source must be one of {', '.join(VECTOR_SOURCES)}")
    name = VECTOR_SOURCES[source]
    try:
        import engine.vector as vector_module  # Kamran's module
        return getattr(vector_module, name)
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(
            f"hybrid arms need engine.vector.{name}(query, dataset, k) from engine/vector/ (not available). "
            "Offline, use engine.hybrid.offline, which binds a lexical stand-in that is not an arm."
        ) from exc


def is_stand_in(vector: object) -> bool:
    return bool(getattr(vector, "is_stand_in", False))


def ranked_passages(vector: VectorSearch, query: str, dataset: str, k: int) -> list[str]:
    out: list[str] = []
    for vid, _score in vector(query, dataset, k):
        pid = passage_of(str(vid))
        if pid not in out:
            out.append(pid)
    return out
