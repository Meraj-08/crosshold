"""Fusion modes (engine/hybrid/fusion.py), bridge roots in the graph walk, and the dev grid. No network, no model."""
import json
import random

import pytest

from engine.hybrid import fusion as F
from engine.hybrid.arms import HYBRID, HybridConfig, fuse, make_retriever
from engine.hybrid.fusion import GraphSupport
from engine.hybrid.tests.test_retrieval import DS, P1, P2, P3, P5, Q_FLAT, Q_WALK, corpus_file, retriever  # noqa: F401

V = [f"v{i}" for i in range(1, 13)]                 # a vector list, best first


def g(pid, score, roots=1):
    return GraphSupport(pid, score, roots)


def test_rrf_mode_is_the_old_fusion_and_the_default():
    graph = [g("v9", 3.0), g("x1", 2.0), g("v2", 1.0)]
    expected = fuse([["v9", "x1", "v2"], V], 60)
    assert F.fuse("rrf", V, graph, graph_k=50, rrf_k=60, lift=5, support="any", top_k=10, insert_slots=2) == expected
    assert F.fuse("rrf", V, graph, graph_k=1, rrf_k=60, lift=5, support="any", top_k=10, insert_slots=2) == fuse([["v9"], V], 60)
    assert HybridConfig().fusion == "rrf"                    # the mode's own default; HYBRID is frozen otherwise


def test_the_frozen_config():
    """freeze-fmqa-v2 (unchanged from v1): chosen on the 90 tuning questions on the real graph. Changing it breaks the freeze."""
    from engine.hybrid.arms import HYBRID_NO_WALK
    assert (HYBRID.vector_source, HYBRID.fusion, HYBRID.insert_slots, HYBRID.lift, HYBRID.support, HYBRID.rrf_k, HYBRID.vector_k) == \
        ("filtered", "bridge-insert", 1, 5.0, "any", 60, 50)
    assert HYBRID.walk.walk and not HYBRID_NO_WALK.walk.walk
    assert HYBRID_NO_WALK == HybridConfig(**{**HYBRID.__dict__, "walk": HYBRID.walk.without_walk()})   # walk is the only difference


def test_the_vector_list_is_search_filtered(monkeypatch):
    import sys, types
    from engine.hybrid.vector import default_vector
    module = types.ModuleType("engine.vector")
    module.search, module.search_filtered = (lambda q, d, k: [("dense", 1.0)]), (lambda q, d, k: [("filtered", 1.0)])
    monkeypatch.setitem(sys.modules, "engine.vector", module)
    assert default_vector() is module.search_filtered and default_vector(HYBRID.vector_source) is module.search_filtered
    assert default_vector("dense") is module.search
    with pytest.raises(ValueError):
        HybridConfig(vector_source="bm25")


def test_real_stores_need_an_explicit_namespace(monkeypatch, corpus_file):  # noqa: F811
    monkeypatch.delenv("CROSSHOLD_NAMESPACE", raising=False)
    for store in ("hydradb", "kuzu:/somewhere/fmqa-real.kuzu"):
        for arm in ("hybrid", "hybrid_no_walk", "selfgraph_stock"):
            r = make_retriever(arm, store=store, corpus_file=corpus_file, vector=FixedVector([P1]), allow_stand_in=True) \
                if arm != "selfgraph_stock" else make_retriever(arm, store=store, corpus_file=corpus_file)
            with pytest.raises(RuntimeError, match="CROSSHOLD_NAMESPACE"):
                r(Q_FLAT, DS, 10, 6000)
    r = make_retriever("hybrid", store="memory", corpus_file=corpus_file, vector=FixedVector([P5]), allow_stand_in=True)
    assert r(Q_FLAT, DS, 10, 6000)["passage_ids"][0] == P5               # memory: the dataset name is fine
    assert r.settings["fusion"] == "bridge-insert" and r.settings["namespace"] is None
    monkeypatch.setenv("CROSSHOLD_NAMESPACE", "fmqa-real")
    named = make_retriever("hybrid", store="kuzu:/x/fmqa-real.kuzu", corpus_file=corpus_file, vector=FixedVector([P5]), allow_stand_in=True)
    assert named.settings["namespace"] == "fmqa-real" and named.settings["store"] == "kuzu:/x/fmqa-real.kuzu"


def test_rescore_never_inserts_and_keeps_every_vector_passage():
    graph = [g("x1", 9.0, 3), g("v12", 5.0), g("x2", 4.0, 2)]
    for lift in (0, 2, 5, 10, 100):
        for support in F.SUPPORT:
            out = F.rescore(V, graph, lift, support)
            assert sorted(out) == sorted(V) and len(out) == len(V)


def test_rescore_lift_is_bounded():
    rng = random.Random(7)
    for _ in range(200):
        graph = [g(p, rng.random() * 3, rng.choice([1, 2])) for p in rng.sample(V, 5)]
        lift = rng.choice([1, 2, 5, 10])
        out = F.rescore(V, graph, lift)
        for p in V:
            assert out.index(p) + 1 >= V.index(p) + 1 - lift    # no passage rises more than `lift` positions


def test_rescore_by_strength():
    graph = [g("v8", 4.0), g("v6", 2.0)]                  # strengths 1.0 and 0.5
    assert F.rescore(V, graph, 0) == V                      # no lift: the vector order
    out = F.rescore(V, graph, 4)                            # v8 -> 8 - 4 = 4, ties go to the better vector rank; v6 -> 6 - 2 = 4
    assert out[:6] == ["v1", "v2", "v3", "v4", "v6", "v8"]
    assert F.rescore(V, [g("v3", 0.0)], 5) == V            # zero graph score: no lift


def test_rescore_bridge_support_boosts_bridges_only():
    graph = [g("v9", 4.0, 1), g("v10", 2.0, 2)]
    out = F.rescore(V, graph, 8, support="bridge")
    assert out.index("v9") >= V.index("v9")                 # reached from one entry: never lifted (v10 may pass it)
    assert out.index("v10") < V.index("v10")
    assert F.strengths(graph, "bridge") == {"v10": 0.5}
    with pytest.raises(ValueError):
        F.strengths(graph, "some")


def test_bridge_insert_adds_only_capped_bridges_at_the_tail_of_top_k():
    graph = [g("x1", 9.0, 2), g("x2", 8.0, 1), g("x3", 7.0, 3), g("x4", 6.0, 2), g("v3", 5.0, 2)]
    out = F.bridge_insert(V, graph, 0, "any", 10, 2)
    assert out[8:10] == ["x1", "x3"]                        # best bridges first, at top_k - slots
    assert out[:8] == V[:8] and "x2" not in out and "x4" not in out
    assert len(out) == len(V) + 2
    assert F.bridge_insert(V, graph, 0, "any", 10, 0) == V
    assert F.bridge_insert(V, [g("x2", 8.0, 1)], 0, "any", 10, 3) == V   # no bridge outside the head: nothing inserted
    with pytest.raises(ValueError):
        F.bridge_insert(V, graph, 0, "any", 10, 11)


def test_bridge_insert_does_not_duplicate_a_bridge_already_in_the_head():
    out = F.bridge_insert(V, [g("v2", 5.0, 2), g("v11", 4.0, 2)], 0, "any", 10, 2)
    assert out.count("v2") == 1 and out.count("v11") == 1 and out.index("v11") == 9


def test_config_validation():
    with pytest.raises(ValueError, match="fusion"):
        HybridConfig(fusion="max")
    with pytest.raises(ValueError, match="support"):
        HybridConfig(support="strong")
    with pytest.raises(ValueError, match="unknown fusion"):
        F.fuse("max", V, [], graph_k=5, rrf_k=60, lift=5, support="any", top_k=10, insert_slots=2)


class FixedVector:
    is_stand_in = True

    def __init__(self, order):
        self.order = order

    def __call__(self, query, dataset, k):
        return [(p, 1.0) for p in self.order[:k]]


def test_graph_candidates_record_their_entry_roots(corpus_file):  # noqa: F811
    """Duke Energy and Sabal Trail are both named in Q_WALK: P1's HOLDS_STAKE_IN fact joins two entry entities."""
    import asyncio  # noqa: F401
    from engine.graph.entry import find_entry_nodes
    from engine.graph.walk import graph_candidates
    from engine.hybrid.runtime import runtime

    rt = runtime()

    async def go():
        graph = await rt.graph("memory", DS)
        catalog = await rt.catalog("memory", DS)
        corpus = rt.corpus(DS, corpus_file)
        entries = find_entry_nodes(Q_WALK, catalog)
        return entries, await graph_candidates(graph, Q_WALK, entries, catalog, corpus.meta, HYBRID.walk)

    entries, cands = rt.run(go())
    by = {c.passage_id: c for c in cands}
    assert by[P1].roots <= set(entries.ids) and len(by[P1].roots) >= 2
    assert all(c.roots for c in cands)


def test_rescore_arm_returns_only_vector_passages(corpus_file):  # noqa: F811
    vec = FixedVector([P5, P3])
    plain = retriever("hybrid", corpus_file, vector=vec)(Q_WALK, DS, 10, 6000)
    assert P1 in plain["passage_ids"]                      # rrf inserts graph passages
    for fusion in ("rescore",):
        r = make_retriever("hybrid", store="memory", corpus_file=corpus_file, vector=vec, allow_stand_in=True,
                           config=HybridConfig(fusion=fusion, lift=5))(Q_WALK, DS, 10, 6000)
        assert set(r["passage_ids"]) <= {P5, P3}
    r = make_retriever("hybrid_no_walk", store="memory", corpus_file=corpus_file, vector=vec, allow_stand_in=True,
                       config=HybridConfig(walk=HYBRID.walk.without_walk(), fusion="bridge-insert", insert_slots=1))(Q_WALK, DS, 10, 6000)
    assert r["passage_ids"][:2] == [P5, P3] and len(r["passage_ids"]) <= 3


def test_grid_settings_and_dev_only(tmp_path):
    from engine.hybrid import grid
    names = [s["name"] for s in grid.settings()]
    assert len(names) == len(set(names)) == 2 * (2 + 6 + 3)
    frozen = tmp_path / "datasets" / DS / "frozen"
    frozen.mkdir(parents=True)
    (frozen / "dev_ids.json").write_text('["q"]')
    (frozen / "test_ids.json").write_text('["t"]')
    with pytest.raises(SystemExit, match="make questions"):
        grid.dev_questions(tmp_path, DS)
    (tmp_path / "data" / DS).mkdir(parents=True)
    (tmp_path / "data" / DS / "questions.jsonl").write_text('{"question_id": "q", "question": "Q?"}\n{"question_id": "t", "question": "T?"}\n')
    assert grid.dev_questions(tmp_path, DS) == [("q", "Q?")]          # the test question is never read


def test_grid_scores_each_setting_against_its_vector_list(tmp_path):
    """On the made-up dev slice of the generation tests: a fabricated graph and vector list, scored paired."""
    from engine.generation.tests.support import CORPUS, DEV, FM, IDS, build_root
    from engine.hybrid import grid
    root = build_root(tmp_path)
    texts = {p: f"{c['company']} {c['text']}" for p, c in CORPUS.items()}
    data = {q: {"vector": {"bm25": [IDS[5], IDS[4], IDS[3]]},
                "graph": {True: [g(IDS[0], 2.0, 2), g(IDS[4], 1.0)], False: [g(IDS[4], 1.0)]}} for q in DEV}
    report = grid.run_grid("kuzu:/somewhere/finmultihopqa-standin.kuzu", lists=("bm25",), out=tmp_path / "grid", root=root,
                           data=data, texts=texts, bootstrap_reps=100, log=lambda *_: None)
    assert report["stand_in"] and "STAND-IN" in report["note"] and report["split"] == "dev"
    rows = {r["setting"]: r for r in report["rows"]}
    assert len(rows) == 1 + len(grid.settings())
    assert "d_recall" not in rows["base"] and rows["rescore_l2_any_walk"]["d_recall"] == 0     # rescore cannot add a passage
    ins = rows["bridge_insert_s1_walk"]
    assert ins["d_recall"] is not None and ins["d_recall_ci"] is not None
    md = (tmp_path / "grid" / "grid.md").read_text()
    assert "STAND-IN GRAPH" in md and "| bm25 | **alone** |" in md
    assert json.loads((tmp_path / "grid" / "grid.json").read_text())["questions"] == len(DEV)


def test_bm25_list_matches_engine_vector_bm25_without_embeddings(tmp_path, monkeypatch):
    """The grid's BM25 list scores passages by their best chunk with engine/vector's chunking and BM25."""
    from engine.generation.tests.support import CORPUS, FM, build_root
    from engine.hybrid import grid
    from engine.vector.index import BM25, chunk_corpus
    root = build_root(tmp_path)
    monkeypatch.setenv("CROSSHOLD_ROOT", str(root))
    grid._bm25.clear()
    got = grid.search_bm25("General Motors joint ventures", FM, 3)
    chunks = chunk_corpus(list(CORPUS.values()))
    scores = BM25([c.text for c in chunks]).scores("General Motors joint ventures")
    best = {}
    for c, s in zip(chunks, scores):
        if s > 0:
            best[c.passage_id] = max(best.get(c.passage_id, 0), float(s))
    expected = sorted(best, key=lambda p: (-best[p], p))[:3]
    assert [p for p, _ in got] == expected and got[0][0].startswith("GM_")
    assert grid.available_lists(FM, ["dense", "filtered", "bm25"]) == ["bm25"]   # no embeddings in the made-up root
    grid._bm25.clear()


def test_grid_refuses_a_graph_that_reaches_nothing(tmp_path):
    """An empty graph side (a wrong namespace, say) would make every setting equal its vector list. The grid stops."""
    from engine.generation.tests.support import DEV, IDS, build_root
    from engine.hybrid import grid
    root = build_root(tmp_path)
    data = {q: {"vector": {"bm25": [IDS[5], IDS[4]]}, "graph": {True: [], False: []}} for q in DEV}
    with pytest.raises(SystemExit, match="no candidate for any of the 3 questions"):
        grid.run_grid("kuzu:/x/real.kuzu", lists=("bm25",), out=tmp_path / "grid", root=root, data=data, texts={}, namespace="wrong",
                      log=lambda *_: None)
    assert not (tmp_path / "grid" / "grid.md").exists()


def test_a_real_graph_needs_an_explicit_namespace(capsys):
    from engine.hybrid import grid
    with pytest.raises(SystemExit):
        grid.main(["--store", "memory-but-real", "--lists", "bm25"])
    with pytest.raises(SystemExit):
        grid.main(["--store", "hydradb", "--lists", "bm25"])
    assert "--namespace is required for a real graph" in capsys.readouterr().err
