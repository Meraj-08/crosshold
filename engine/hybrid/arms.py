"""The three graph arms behind one signature (contracts section 3):

    retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict
    {"passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"}

Importable as `engine.hybrid.arms:selfgraph_stock`, `:hybrid`, `:hybrid_no_walk`. They read the
store from CROSSHOLD_STORE (default "hydradb"; "memory" or "kuzu:<path>" offline) and the corpus
from data/<dataset>/corpus.jsonl. hybrid arms use engine.vector.search (Kamran's).
`make_retriever(arm, ...)` binds other stores, corpora or vector backends.

selfgraph_stock: `graph.retrieve(question, budget_tokens=token_budget)` with every other option at
SelfGraph 0.3.0's default (strategy from level "balanced" = bfs, depth 3, k 20 seeds, max_nodes 200,
BM25 seeds, no rerank) on the same graph and namespace. Its passage records, in SelfGraph's order,
are mapped from chunk ids to benchmark passage ids, then cut by the shared budget rule. graph_paths
lists the relations SelfGraph put in its context whose evidence is a returned passage, one hop each.

hybrid: entry nodes from the question (engine/graph/entry.py), graph candidates with the walk on
(engine/graph/walk.py), vector candidates, reciprocal rank fusion, shared budget rule.

hybrid_no_walk: hybrid with WalkParams.walk = False. Nothing else differs (HYBRID_NO_WALK is
HYBRID with that one field replaced; tests check it).

Fusion: HybridConfig.fusion picks the mode (engine/hybrid/fusion.py). The default, "rrf", is RRF
over the graph list (top graph_k by graph score) and the vector list (top vector_k):
score(p) = sum over lists of 1 / (rrf_k + rank), ranks from 1; ties by passage_id. "rescore" lets
the graph only reorder the vector list by a bounded lift; "bridge-insert" also inserts a few bridge
passages. Both are dev-grid options (engine/hybrid/grid.py), not yet the arm's default.

graph_paths: for each returned passage with graph support, its strongest supporting path, cut to
the longest tail whose every hop cites a returned passage (so each hop is backed by text the
answer model sees), in the order of passage_ids; duplicates dropped.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from engine.extraction.prepare import passage_of
from engine.graph.entry import find_entry_nodes
from engine.graph.walk import Candidate, Hop, WalkParams, graph_candidates
from engine.hybrid.budget import apply_budget
from engine.hybrid.fusion import FUSION_MODES, SUPPORT, GraphSupport
from engine.hybrid.fusion import fuse as fuse_lists
from engine.hybrid.runtime import Corpus, runtime
from engine.hybrid.vector import VECTOR_SOURCES, VectorSearch, default_vector, is_stand_in, ranked_passages

ARMS = ("selfgraph_stock", "hybrid", "hybrid_no_walk")
STOCK_PATH_RELATIONS = 30  # relation records of SelfGraph's context checked for evidence


@dataclass(frozen=True)
class HybridConfig:
    walk: WalkParams = field(default_factory=WalkParams)
    vector_k: int = 50
    graph_k: int = 50
    rrf_k: int = 60
    vector_source: str = "filtered"  # the engine.vector search behind the vector list: filtered (search_filtered) | dense (search)
    fusion: str = "rrf"        # rrf | rescore | bridge-insert (engine/hybrid/fusion.py)
    lift: float = 5.0          # rescore, bridge-insert: most positions a graph-supported passage can rise
    support: str = "any"       # rescore, bridge-insert: "any" graph-reached passage, or "bridge" passages only
    insert_slots: int = 2      # bridge-insert: most bridge passages inserted

    def __post_init__(self) -> None:
        if self.fusion not in FUSION_MODES:
            raise ValueError(f"fusion must be one of {', '.join(FUSION_MODES)}")
        if self.support not in SUPPORT:
            raise ValueError(f"support must be one of {', '.join(SUPPORT)}")
        if self.vector_source not in VECTOR_SOURCES:
            raise ValueError(f"vector_source must be one of {', '.join(VECTOR_SOURCES)}")


# FROZEN for the official FinMultiHopQA runs (freeze-fmqa-v2: v1's configuration, re-frozen after the post-freeze review
# fixes). Chosen on the 90 tuning questions only, on the real Sonnet 5.5 graph (engine/hybrid/README.md). Do not change.
HYBRID = HybridConfig(vector_source="filtered", fusion="bridge-insert", insert_slots=1, lift=5.0, support="any",
                      rrf_k=60, vector_k=50)
HYBRID_NO_WALK = replace(HYBRID, walk=HYBRID.walk.without_walk())


def fuse(lists: list[list[str]], k: int) -> list[str]:
    from engine.hybrid.fusion import rrf
    return rrf(lists, k)


def graph_support(cands: list[Candidate]) -> list[GraphSupport]:
    return [GraphSupport(c.passage_id, c.score, len(c.roots)) for c in cands]


def fused_order(vector_list: list[str], cands: list[Candidate], config: "HybridConfig", top_k: int) -> list[str]:
    return fuse_lists(config.fusion, vector_list, graph_support(cands), graph_k=config.graph_k, rrf_k=config.rrf_k,
                      lift=config.lift, support=config.support, top_k=top_k, insert_slots=config.insert_slots)


def supported_paths(order: list[str], cands: dict[str, Candidate]) -> list[list[dict]]:
    returned = set(order)
    out, seen = [], set()
    for pid in order:
        c = cands.get(pid)
        if c is None or not c.path:
            continue
        path = list(c.path)
        while path and any(h.passage_id not in returned for h in path):
            path = path[1:]
        key = tuple(path)
        if path and key not in seen:
            seen.add(key)
            out.append([h.to_dict() for h in path])
    return out


def ranked_context(question, dataset, ranked, corpus, top_k, token_budget, window_version):
    """Apply the context budget after ranking. Whole parent passages remain the default."""
    if window_version is not None:
        from engine.hybrid.finrate_windows import select, validate

        validate(dataset, window_version)
        return select(question, ranked, corpus.rows, top_k, token_budget)
    order, tokens = apply_budget(ranked, corpus.texts, top_k, token_budget)
    return {"passage_ids": order, "passages": [corpus.texts[p] for p in order], "tokens": tokens}


def _result(context, paths, started):
    result = {
        "passage_ids": context["passage_ids"],
        "passages": context["passages"],
        "graph_paths": paths,
        "retrieval_ms": round((time.perf_counter() - started) * 1000, 1),
        "tokens": context["tokens"],
    }
    if "window_ids" in context:
        result.update(window_ids=context["window_ids"], window_version=context["window_version"])
    return result


async def hybrid_retrieve(question, dataset, top_k, token_budget, *, graph, catalog, corpus, vector, config, window_version=None):
    started = time.perf_counter()
    entries = find_entry_nodes(question, catalog)
    cands = await graph_candidates(graph, question, entries, catalog, corpus.meta, config.walk)
    vector_list = [p for p in ranked_passages(vector, question, dataset, config.vector_k) if p in corpus.texts]
    ranked = fused_order(vector_list, cands, config, top_k)
    result = ranked_context(question, dataset, ranked, corpus, top_k, token_budget, window_version)
    paths = supported_paths(result["passage_ids"], {c.passage_id: c for c in cands})
    return _result(result, paths, started)


async def stock_retrieve(question, dataset, top_k, token_budget, *, graph, corpus, window_version=None):  # noqa: ARG001
    started = time.perf_counter()
    res = await graph.retrieve(question, budget_tokens=token_budget)
    ranked: list[str] = []
    for rec in res.context_records:
        if rec.kind != "passage":
            continue
        piece = corpus.piece_of_version.get(rec.id.split(":chunk:")[0])
        if piece is not None and passage_of(piece) not in ranked:
            ranked.append(passage_of(piece))
    result = ranked_context(question, dataset, ranked, corpus, top_k, token_budget, window_version)
    returned = set(result["passage_ids"])
    names = {e.id: e.name for e in res.subgraph.entities}
    rels = {r.id: r for r in res.subgraph.relations}
    paths = []
    rel_records = [rec.id for rec in res.context_records if rec.kind == "relation" and rec.id in rels]
    for rid in rel_records[:STOCK_PATH_RELATIONS]:
        page = await graph.relations.evidence(rid, limit=20)
        hits = sorted({passage_of(ev.source_id) for ev in page.items if ev.source_id} & returned)
        if hits:
            r = rels[rid]
            hop = Hop(names.get(r.from_entity, r.from_entity), r.type, names.get(r.to_entity, r.to_entity), hits[0])
            paths.append([hop.to_dict()])
    return _result(result, paths, started)


def make_retriever(
    arm: str,
    *,
    store: str | None = None,
    vector: VectorSearch | None = None,
    corpus_file: str | None = None,
    allow_stand_in: bool = False,
    config: HybridConfig | None = None,
    namespace: str | None = None,
    window_version: str | None = None,
    allow_default_namespace: bool = False,
) -> Callable[[str, str, int, int], dict]:
    """A retrieve(question, dataset, top_k, token_budget) function for one arm.

    The graph namespace is `namespace`, else CROSSHOLD_NAMESPACE. A real store (hydradb, or a Kuzu file whose name does
    not say standin) must have one named: opened under the wrong namespace a real graph returns nothing, silently.
    Only the in-memory store, stand-in graphs and callers that built their own graph under the dataset's name
    (allow_default_namespace=True, as engine.hybrid.offline does) may fall back to the dataset name."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}: {', '.join(ARMS)}")
    rt = runtime()

    def store_kind() -> str:
        return store or os.environ.get("CROSSHOLD_STORE", "hydradb")

    def graph_namespace() -> str | None:
        chosen_ns = namespace or os.environ.get("CROSSHOLD_NAMESPACE") or None
        kind = store_kind()
        if chosen_ns is None and not allow_default_namespace and kind != "memory" and "standin" not in kind:
            raise RuntimeError(
                f"{arm}: no graph namespace for store {kind!r}. Set CROSSHOLD_NAMESPACE to the namespace the graph was written "
                f"under (see its ingest manifest). Opening the wrong one returns an empty graph.")
        return chosen_ns

    if arm == "selfgraph_stock":

        def retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
            corpus = rt.corpus(dataset, corpus_file)

            ns = graph_namespace()

            async def go():
                graph = await rt.graph(store_kind(), dataset, ns)
                return await stock_retrieve(question, dataset, top_k, token_budget, graph=graph, corpus=corpus,
                                            window_version=window_version)

            return rt.run(go())

        retrieve.__name__ = arm
        retrieve.window_version = window_version
        return retrieve

    cfg = config or (HYBRID if arm == "hybrid" else HYBRID_NO_WALK)
    if config is not None and (config.walk.walk != (arm == "hybrid")):
        raise ValueError(f"{arm} must have walk={'on' if arm == 'hybrid' else 'off'}")
    chosen: list[VectorSearch] = [vector] if vector is not None else []
    if vector is not None and is_stand_in(vector) and not allow_stand_in:
        raise ValueError("a stand-in vector backend is not an arm; pass allow_stand_in=True for offline runs only")

    def retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
        ns = graph_namespace()
        if not chosen:
            chosen.append(default_vector(cfg.vector_source))
        corpus = rt.corpus(dataset, corpus_file)

        async def go():
            graph = await rt.graph(store_kind(), dataset, ns)
            catalog = await rt.catalog(store_kind(), dataset, ns)
            return await hybrid_retrieve(
                question, dataset, top_k, token_budget,
                graph=graph, catalog=catalog, corpus=corpus, vector=chosen[0], config=cfg, window_version=window_version,
            )

        return rt.run(go())

    retrieve.__name__ = arm
    retrieve.window_version = window_version
    retrieve.stand_in = vector is not None and is_stand_in(vector)
    retrieve.settings = {"vector_source": "bound in code" if vector is not None else cfg.vector_source, "fusion": cfg.fusion,
                         "insert_slots": cfg.insert_slots, "lift": cfg.lift, "support": cfg.support, "rrf_k": cfg.rrf_k,
                         "vector_k": cfg.vector_k, "graph_k": cfg.graph_k, "walk": cfg.walk.walk,
                         "store": store or os.environ.get("CROSSHOLD_STORE", "hydradb"),
                         "namespace": namespace or os.environ.get("CROSSHOLD_NAMESPACE")}
    return retrieve


_bound: dict[str, Callable] = {}


def _arm(name: str) -> Callable:
    if name not in _bound:
        _bound[name] = make_retriever(name)
    return _bound[name]


def selfgraph_stock(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
    return _arm("selfgraph_stock")(question, dataset, top_k, token_budget)


def hybrid(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
    return _arm("hybrid")(question, dataset, top_k, token_budget)


def hybrid_no_walk(question: str, dataset: str, top_k: int, token_budget: int) -> dict:
    return _arm("hybrid_no_walk")(question, dataset, top_k, token_budget)
