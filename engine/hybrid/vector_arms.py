"""The two vector baseline arms as retrieve() functions. Adapters only: no retrieval logic lives here.

    engine.hybrid.vector_arms:vector            dense vector search, the required baseline
    engine.hybrid.vector_arms:vector_filtered   dense plus keyword search with a company and year filter and a reranker

Both arms are Kamran's (engine/vector/, engine/reranker/). This file turns the ranked list his search
returns into the contract's retrieval result (section 3), so the generation runner, the scorer and the
backend take these arms exactly as they take the graph arms: one signature, one budget rule, corpus text.

What it needs from engine/vector/:

    engine.vector.search(query, dataset, k)           -> [(id, score), ...] best first      for `vector`
    engine.vector.search_filtered(query, dataset, k)  -> the same shape                     for `vector_filtered`

`search` is the interface hybrid already calls (engine/hybrid/vector.py): id is a passage id or a
piece id "<passage_id>#<n>", scores are used for order only, and it gets the question text and nothing
else. `search_filtered` is an ASSUMED name for the second arm's entry point; nothing has fixed it yet.
Another function is bound without touching this file: CROSSHOLD_VECTOR=module:function,
CROSSHOLD_VECTOR_FILTERED=module:function, or make_vector_retriever(arm, search=...).

What the adapter does with the list, the same for both arms and the same as hybrid does with its
vector list: map pieces to passages keeping the best rank, drop ids that are not in the corpus, apply
the shared budget rule (engine/hybrid/budget.py) up to top_k, return no graph paths.
"""
from __future__ import annotations

import importlib
import os
import time
from collections.abc import Callable

from engine.hybrid.arms import HYBRID, _result, ranked_context
from engine.hybrid.runtime import runtime
from engine.hybrid.vector import VectorSearch, is_stand_in, ranked_passages

# arm -> (where its search function is by default, the variable that names another one)
VECTOR_ARMS = {"vector": ("engine.vector:search", "CROSSHOLD_VECTOR"),
               "vector_filtered": ("engine.vector:search_filtered", "CROSSHOLD_VECTOR_FILTERED")}
FETCH_K = HYBRID.vector_k  # candidates asked of the search, the same number hybrid takes from it


def search_spec(arm: str) -> str:
    default, variable = VECTOR_ARMS[arm]
    return os.environ.get(variable) or default


def load_search(arm: str) -> VectorSearch:
    """Kamran's search function for an arm, or a RuntimeError that says exactly what is missing."""
    spec = search_spec(arm)
    module, _, name = spec.partition(":")
    try:
        return getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError, ValueError) as exc:
        raise RuntimeError(
            f"the {arm} arm needs {module}.{name}(query, dataset, k) -> [(passage or piece id, score), ...] best first "
            f"(not available yet: {type(exc).__name__}). Offline, use offline_vector_retrievers(), whose lexical "
            f"stand-in is not an arm."
        ) from exc


def make_vector_retriever(
    arm: str,
    *,
    search: VectorSearch | None = None,
    corpus_file: str | None = None,
    allow_stand_in: bool = False,
    fetch_k: int = FETCH_K,
    window_version: str | None = None,
) -> Callable[[str, str, int, int], dict]:
    """A retrieve(question, dataset, top_k, token_budget) function for one vector arm."""
    if arm not in VECTOR_ARMS:
        raise ValueError(f"unknown vector arm {arm!r}: {', '.join(VECTOR_ARMS)}")
    if search is not None and is_stand_in(search) and not allow_stand_in:
        raise ValueError("a stand-in vector backend is not an arm; pass allow_stand_in=True for offline runs only")
    chosen: list[VectorSearch] = [search] if search is not None else []

    def retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
        if not chosen:
            chosen.append(load_search(arm))
        corpus = runtime().corpus(dataset, corpus_file)
        started = time.perf_counter()
        ranked = [p for p in ranked_passages(chosen[0], question, dataset, max(fetch_k, top_k)) if p in corpus.texts]
        context = ranked_context(question, dataset, ranked, corpus, top_k, token_budget, window_version)
        return _result(context, [], started)

    retrieve.__name__ = arm
    retrieve.window_version = window_version
    retrieve.stand_in = search is not None and is_stand_in(search)
    retrieve.settings = {"search": "bound in code" if search is not None else search_spec(arm), "fetch_k": fetch_k}
    return retrieve


def offline_vector_retrievers(dataset: str, corpus_file: str | None = None, *, window_version=None) -> dict:
    """Both arms over the LEXICAL STAND-IN, as standin_vector and standin_vector_filtered: a check that the
    arms reach the runner and the scorer, not a result. Both use the same stand-in, so they differ in name only."""
    from engine.hybrid.offline import stand_in_vector

    retrievers = {}
    for arm in VECTOR_ARMS:
        retrieve = make_vector_retriever(arm, search=stand_in_vector(dataset, corpus_file), corpus_file=corpus_file,
                                         allow_stand_in=True, window_version=window_version)
        retrieve.stand_in = True
        retrieve.arm = "standin_" + arm
        retrieve.dataset = dataset
        retrieve.spec = f"engine.hybrid.vector_arms:offline_vector_retrievers[{retrieve.arm}]"
        retrievers[retrieve.arm] = retrieve
    return retrievers


_bound: dict[str, Callable] = {}


def _arm(name: str) -> Callable:
    if name not in _bound:
        _bound[name] = make_vector_retriever(name)
    return _bound[name]


def vector(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
    return _arm("vector")(question, dataset, top_k, token_budget)


def vector_filtered(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
    return _arm("vector_filtered")(question, dataset, top_k, token_budget)
