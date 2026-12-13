"""The vector baseline arms reach the same runner and scorer as the graph arms. No network, no model,
and no vector index: Kamran's search is stood in for by fixed lists and by a made-up engine.vector module."""
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from engine.generation import run as R
from engine.generation.tests.support import DEV, FM, IDS, PASSAGES, PRICED_MODEL, Transport, build_root, fake_client
from engine.hybrid import vector_arms
from engine.hybrid.budget import apply_budget, estimate_tokens, passage_text
from engine.hybrid.vector_arms import load_search, make_vector_retriever, offline_vector_retrievers

REPO = Path(__file__).resolve().parents[3]
KEYS = ["passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"]


def fixed(order, calls=None):
    """A search(query, dataset, k) that always returns `order`, best first, like Kamran's will."""
    def search(query, dataset, k):
        if calls is not None:
            calls.append((query, dataset, k))
        return [(pid, 1.0 / rank) for rank, pid in enumerate(order[:k], 1)]
    return search


@pytest.fixture()
def root(tmp_path):
    return build_root(tmp_path)


@pytest.fixture()
def corpus_file(root):
    return str(root / "data" / FM / "corpus.jsonl")


def test_result_has_the_contract_shape_and_the_search_order(corpus_file):
    calls = []
    retrieve = make_vector_retriever("vector", search=fixed([IDS[3], IDS[0], IDS[5]], calls), corpus_file=corpus_file)
    result = retrieve("What does GM say about joint ventures?", FM, 10, 6000)
    assert list(result) == KEYS
    assert result["passage_ids"] == [IDS[3], IDS[0], IDS[5]]
    assert result["passages"] == [passage_text(PASSAGES[i]) for i in (3, 0, 5)]
    assert result["graph_paths"] == [] and result["retrieval_ms"] >= 0
    assert calls == [("What does GM say about joint ventures?", FM, vector_arms.FETCH_K)]   # the question and nothing else
    assert not retrieve.stand_in and retrieve.__name__ == "vector"


def test_pieces_map_to_passages_and_unknown_ids_are_dropped(corpus_file):
    order = [f"{IDS[2]}#1", f"{IDS[2]}#0", "XOM_10k_2024.pdf|page_9|chunk_9", IDS[4], f"{IDS[4]}#0"]
    result = make_vector_retriever("vector_filtered", search=fixed(order), corpus_file=corpus_file)("q", FM, 10, 6000)
    assert result["passage_ids"] == [IDS[2], IDS[4]]


def test_top_k_and_the_shared_budget_rule_apply(corpus_file):
    retrieve = make_vector_retriever("vector", search=fixed(IDS), corpus_file=corpus_file)
    assert retrieve("q", FM, 2, 6000)["passage_ids"] == IDS[:2]
    texts = {p["passage_id"]: passage_text(p) for p in PASSAGES}
    budget = estimate_tokens("[P1] " + texts[IDS[0]]) + 40          # room for the first passage, not for the long second one
    result = retrieve("q", FM, 10, budget)
    assert (result["passage_ids"], result["tokens"]) == apply_budget(IDS, texts, 10, budget)
    assert IDS[1] not in result["passage_ids"] and result["tokens"] <= budget


def test_a_stand_in_search_is_never_an_arm(corpus_file):
    stand_in = fixed(IDS)
    stand_in.is_stand_in = True
    with pytest.raises(ValueError, match="not an arm"):
        make_vector_retriever("vector", search=stand_in)
    assert make_vector_retriever("vector", search=stand_in, corpus_file=corpus_file, allow_stand_in=True).stand_in
    with pytest.raises(ValueError, match="unknown vector arm"):
        make_vector_retriever("hybrid")


def test_each_arm_binds_its_own_function_from_engine_vector(monkeypatch, corpus_file):
    module = types.ModuleType("engine.vector")
    module.search, module.search_filtered = fixed([IDS[0]]), fixed([IDS[5]])
    monkeypatch.setitem(sys.modules, "engine.vector", module)
    assert load_search("vector") is module.search and load_search("vector_filtered") is module.search_filtered
    assert make_vector_retriever("vector", corpus_file=corpus_file)("q", FM, 10, 6000)["passage_ids"] == [IDS[0]]
    assert make_vector_retriever("vector_filtered", corpus_file=corpus_file)("q", FM, 10, 6000)["passage_ids"] == [IDS[5]]
    assert make_vector_retriever("vector_filtered").settings == {"search": "engine.vector:search_filtered", "fetch_k": 50}


def test_what_is_missing_is_named(monkeypatch):
    monkeypatch.setitem(sys.modules, "engine.vector", None)                     # no module at all, as today
    with pytest.raises(RuntimeError, match=r"vector arm needs engine\.vector\.search\(query, dataset, k\)"):
        load_search("vector")
    module = types.ModuleType("engine.vector")
    module.search = fixed(IDS)
    monkeypatch.setitem(sys.modules, "engine.vector", module)                   # dense is there, the filtered entry is not
    with pytest.raises(RuntimeError, match=r"vector_filtered arm needs engine\.vector\.search_filtered"):
        load_search("vector_filtered")


def test_another_function_can_be_named_without_code(monkeypatch):
    module = types.ModuleType("kamran_search")
    module.hybrid_bm25_rerank = fixed([IDS[4]])
    monkeypatch.setitem(sys.modules, "kamran_search", module)
    monkeypatch.setenv("CROSSHOLD_VECTOR_FILTERED", "kamran_search:hybrid_bm25_rerank")
    assert load_search("vector_filtered") is module.hybrid_bm25_rerank


def score(root, *arms):
    return subprocess.run([sys.executable, str(REPO / "evaluation" / FM / "score.py"), "--split", "dev", *arms, "--bootstrap-reps", "200",
                           "--results-dir", str(root / "results" / FM), "--frozen-dir", str(root / "datasets" / FM / "frozen")],
                          capture_output=True, text=True)


def test_real_arm_names_go_through_the_runner_and_the_scorer(monkeypatch, root, corpus_file):
    """`vector` and `vector_filtered`, imported by name as the runner does, with a made-up search and model."""
    searches = {"vector": fixed([IDS[3], IDS[4], IDS[0]]), "vector_filtered": fixed([IDS[4], IDS[2]])}
    monkeypatch.setattr(vector_arms, "_bound", {a: make_vector_retriever(a, search=s, corpus_file=corpus_file) for a, s in searches.items()})
    monkeypatch.setattr(R, "api_client", lambda model, cache_dir, **o: fake_client(cache_dir, Transport(), model=model, **o))
    for arm in searches:
        manifest = R.run(split="dev", arm=arm, retrieve=f"engine.hybrid.vector_arms:{arm}", model=PRICED_MODEL, allow_api_calls=True,
                         max_usd=1.0, root=root, log=lambda line: None)
        assert manifest["complete"] and not manifest["stand_in"] and manifest["retrieve"] == f"engine.hybrid.vector_arms:{arm}"
        rows = [json.loads(line) for line in (root / "results" / FM / arm / "answers.jsonl").read_text().split("\n") if line]
        assert [r["question_id"] for r in rows] == DEV and all(r["arm"] == arm and r["graph_paths"] == [] for r in rows)
        assert rows[0]["passage_ids"] == [pid for pid, _ in searches[arm]("q", FM, 10)]
    scored = score(root, "vector", "vector_filtered")
    assert scored.returncode == 0, scored.stderr
    assert "vector: 3 of 3 questions answered" in scored.stdout and "vector minus vector_filtered" in scored.stdout
    assert "paired bootstrap 95%" in scored.stdout


def test_offline_stand_ins_go_through_the_runner_and_the_scorer_under_stand_in_names(root, corpus_file):
    retrievers = offline_vector_retrievers(FM, corpus_file)
    assert set(retrievers) == {"standin_vector", "standin_vector_filtered"}
    for arm, retrieve in retrievers.items():
        assert retrieve.stand_in and retrieve.arm == arm
        with pytest.raises(R.Refused, match="requires arm"):
            R.run(split="dev", arm=arm.removeprefix("standin_"), retrieve=retrieve, root=root)     # never under the real name
        with pytest.raises(R.Refused, match="require dev"):
            R.run(split="retrieval", arm=arm, retrieve=retrieve, root=root)
        with pytest.raises(R.Refused, match="offline_vector_retrievers"):
            R.run(split="dev", arm=arm, retrieve=lambda *args: {}, root=root)
        manifest = R.run(split="dev", arm=arm, retrieve=retrieve, root=root, log=lambda line: None)
        assert manifest["complete"] and manifest["stand_in"]
        assert manifest["retrieve"] == f"engine.hybrid.vector_arms:offline_vector_retrievers[{arm}]"
    scored = score(root, "standin_vector", "standin_vector_filtered")
    assert scored.returncode == 0, scored.stderr
    assert "standin_vector: 3 of 3 questions answered" in scored.stdout
    assert score(root, "standin_vector").returncode == 0
    reported = subprocess.run([sys.executable, str(REPO / "evaluation" / FM / "score.py"), "--split", "retrieval", "standin_vector",
                               "--results-dir", str(root / "results" / FM), "--frozen-dir", str(root / "datasets" / FM / "frozen")],
                              capture_output=True, text=True)
    assert reported.returncode == 2                                             # tuning answers are not a reported score
