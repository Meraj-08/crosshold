"""Retrieval tests on a small hand-built graph in the in-memory store. No network, no model."""
import dataclasses
import json
import re

import pytest

from engine.extraction.pilot import piece_metadata
from engine.extraction.prepare import split_passage
from engine.extraction.spine import build_spine
from engine.graph.entry import EntityCatalog, CatalogEntity, find_entry_nodes
from engine.graph.walk import Candidate, Hop
from engine.hybrid import arms
from engine.hybrid.arms import HYBRID, HYBRID_NO_WALK, fuse, make_retriever, supported_paths
from engine.hybrid.budget import apply_budget, estimate_tokens, passage_text
from engine.hybrid.runtime import runtime
from engine.hybrid.standin_vector import LexicalStandIn
from engine.ontology.schema import company_id, passage_entity_id
from selfgraph import entity_id

DS = "unittest"
P1 = "DUK_10k_2023.pdf|page_1|chunk_1"
P2 = "NEE_10k_2023.pdf|page_2|chunk_1"
P3 = "NEE_10k_2023.pdf|page_3|chunk_1"
P4 = "DUK_10k_2024.pdf|page_4|chunk_1"
P5 = "CVX_10k_2023.pdf|page_5|chunk_1"
P6 = "XOM_10k_2023.pdf|page_6|chunk_1"

ROWS = {
    P1: ("DUK", 2023, "Duke Energy owns a 7.5% interest in Sabal Trail Transmission, a natural gas pipeline."),
    P2: ("NEE", 2023, "NextEra Energy Resources holds a 42.5% interest in Sabal Trail."),
    P3: ("NEE", 2023, "NextEra Energy operates wind and solar plants across Florida."),
    P4: ("DUK", 2024, "Duke Energy reports capital expenditures for its Florida operations."),
    P5: ("CVX", 2023, "Chevron has a 15 percent interest in the Caspian Pipeline Consortium."),
    P6: ("XOM", 2023, "| Item | 2023 |\n|  Revenue   | 100 |\n"),
}

# (passage, from (type, name), relation, to (type, name))
FACTS = [
    (P1, ("Company", "Duke Energy"), "HOLDS_STAKE_IN", ("JointVenture", "Sabal Trail")),
    (P2, ("Company", "NextEra Energy"), "HOLDS_STAKE_IN", ("JointVenture", "Sabal Trail")),
    (P3, ("Company", "NextEra Energy"), "OPERATES_IN", ("Place", "Florida")),
    (P4, ("Company", "Duke Energy"), "REPORTS_METRIC", ("FinancialMetric", "Capital expenditures")),
    (P4, ("Company", "Duke Energy"), "OPERATES_IN", ("Place", "Florida")),
    (P5, ("Company", "Chevron"), "HOLDS_STAKE_IN", ("JointVenture", "Caspian Pipeline Consortium")),
]


def rows():
    return {
        pid: {"passage_id": pid, "dataset": DS, "company": t, "fiscal_year": fy, "filing_type": "10-K",
              "filing_date": None, "section": None, "text": text, "source_url": None}
        for pid, (t, fy, text) in ROWS.items()
    }


def facts_for(pid):
    ents, rels = {}, []
    for p, (ft, fn), rel, (tt, tn) in FACTS:
        if p != pid:
            continue
        ents[(ft, fn)] = {"type": ft, "name": fn}
        ents[(tt, tn)] = {"type": tt, "name": tn}
        src, dst = entity_id(ft, fn), entity_id(tt, tn)
        rels.append({"from_entity": src, "type": rel, "to_entity": dst, "evidence": [{"source_id": f"{pid}#0"}]})
        rels.append({"from_entity": passage_entity_id(pid), "type": "MENTIONS", "to_entity": dst,
                     "evidence": [{"source_id": f"{pid}#0"}]})
    return {"entities": list(ents.values()), "relations": rels}


class NoVector:
    is_stand_in = True

    def __call__(self, query, dataset, k):
        return []


@pytest.fixture(scope="module")
def corpus_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("corpus") / "corpus.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows().values()))
    rt = runtime()

    async def populate():
        g = await rt.graph("memory", DS)
        await g.insert.facts(build_spine(rows().values(), DS))
        for row in rows().values():
            for piece in split_passage(row):
                await g.insert.text(piece.indexed_text, source_id=piece.piece_id,
                                    metadata=piece_metadata(piece, DS), facts=facts_for(row["passage_id"]))

    rt.run(populate())
    return str(path)


def retriever(arm, corpus_file, vector=None, fusion="rrf"):
    """These tests exercise the graph side through RRF, the one mode that lets graph candidates in on their own.
    The frozen arm uses bridge-insert (test_fusion.py checks it)."""
    base = HYBRID if arm == "hybrid" else HYBRID_NO_WALK
    return make_retriever(arm, store="memory", corpus_file=corpus_file, config=dataclasses.replace(base, fusion=fusion),
                          vector=vector if vector is not None else NoVector(), allow_stand_in=True)


Q_WALK = "Where does the partner in Duke Energy's Sabal Trail stake operate?"
Q_FLAT = "What is Chevron's stake in the Caspian Pipeline Consortium?"
KEYS = {"passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"}


def test_walk_finds_two_hop_path_the_control_cannot(corpus_file):
    walk = retriever("hybrid", corpus_file)(Q_WALK, DS, 10, 100000)
    flat = retriever("hybrid_no_walk", corpus_file)(Q_WALK, DS, 10, 100000)
    assert set(walk) == KEYS == set(flat)
    assert walk["passage_ids"][0] == P1 == flat["passage_ids"][0]  # the stated fact between entry nodes
    assert P3 in walk["passage_ids"] and P3 not in flat["passage_ids"]
    two_hop = [p for p in walk["graph_paths"] if len(p) == 2]
    assert {"from": "NextEra Energy", "relation": "HOLDS_STAKE_IN", "to": "Sabal Trail", "passage_id": P2} in two_hop[0]
    assert two_hop[0][-1] == {"from": "NextEra Energy", "relation": "OPERATES_IN", "to": "Florida", "passage_id": P3}
    assert all(len(p) == 1 for p in flat["graph_paths"])
    for res in (walk, flat):  # every hop cites a returned passage
        assert all(h["passage_id"] in res["passage_ids"] for p in res["graph_paths"] for h in p)


def test_arms_are_identical_when_the_walk_adds_nothing(corpus_file):
    walk = retriever("hybrid", corpus_file)(Q_FLAT, DS, 10, 100000)
    flat = retriever("hybrid_no_walk", corpus_file)(Q_FLAT, DS, 10, 100000)
    for k in ("passage_ids", "passages", "graph_paths", "tokens"):
        assert walk[k] == flat[k]
    assert walk["passage_ids"][0] == P5


def test_configs_differ_only_in_the_walk_switch():
    a, b = dataclasses.asdict(HYBRID), dataclasses.asdict(HYBRID_NO_WALK)
    assert a["walk"].pop("walk") is True and b["walk"].pop("walk") is False
    assert a == b
    with pytest.raises(ValueError):
        make_retriever("hybrid_no_walk", config=HYBRID, vector=NoVector(), allow_stand_in=True)


def test_results_are_deterministic(corpus_file):
    r = retriever("hybrid", corpus_file)
    first, second = r(Q_WALK, DS, 10, 100000), r(Q_WALK, DS, 10, 100000)
    for k in ("passage_ids", "graph_paths", "tokens"):
        assert first[k] == second[k]


def test_vector_candidates_are_fused_and_pieces_map_to_passages(corpus_file):
    class PieceVector(NoVector):
        def __call__(self, query, dataset, k):
            return [(f"{P6}#0", 9.0), (f"{P4}#0", 5.0), (f"{P6}#0", 1.0)]

    res = retriever("hybrid_no_walk", corpus_file, PieceVector())(Q_FLAT, DS, 10, 100000)
    assert P6 in res["passage_ids"] and P4 in res["passage_ids"]
    assert len(res["passage_ids"]) == len(set(res["passage_ids"]))
    assert all("#" not in p for p in res["passage_ids"])


def test_budget_is_applied_and_reported(corpus_file):
    res = retriever("hybrid", corpus_file)(Q_WALK, DS, 2, 100000)
    assert len(res["passage_ids"]) == 2
    texts = [passage_text(rows()[p]) for p in res["passage_ids"]]
    assert res["passages"] == texts
    assert res["tokens"] == sum(estimate_tokens(("\n\n" if i > 1 else "") + f"[P{i}] {t}") for i, t in enumerate(texts, 1))
    tight = retriever("hybrid", corpus_file)(Q_WALK, DS, 10, estimate_tokens("[P1] " + texts[0]))
    assert tight["tokens"] <= estimate_tokens("[P1] " + texts[0]) and len(tight["passage_ids"]) == 1
    assert res["retrieval_ms"] > 0


def test_stock_arm_returns_contract_shape(corpus_file):
    res = make_retriever("selfgraph_stock", store="memory", corpus_file=corpus_file)(Q_FLAT, DS, 10, 8000)
    assert set(res) == KEYS
    assert res["passage_ids"] and set(res["passage_ids"]) <= set(ROWS)
    assert all(h["passage_id"] in res["passage_ids"] for p in res["graph_paths"] for h in p)


def test_stand_in_vector_is_never_an_arm(corpus_file):
    vec = LexicalStandIn(rows())
    assert vec(Q_FLAT, DS, 3)[0][0] == f"{P5}#0"
    with pytest.raises(ValueError):
        make_retriever("hybrid", vector=vec)


def test_plain_arm_functions_need_the_real_vector_index(monkeypatch, corpus_file):
    monkeypatch.setenv("CROSSHOLD_STORE", "memory")
    monkeypatch.setattr(arms, "_bound", {})
    import sys

    monkeypatch.setitem(sys.modules, "engine.vector", None)
    with pytest.raises(RuntimeError, match="engine.vector.search"):
        arms.hybrid(Q_FLAT, DS, 10, 1000)


def test_budget_rule_skips_what_does_not_fit_and_never_cuts():
    texts = {"a": "x" * 400, "b": "y" * 4000, "c": "z" * 40}
    assert apply_budget(["a", "b", "c"], texts, 10, 200) == (["a", "c"], 114)
    assert apply_budget(["a", "b", "c"], texts, 1, 10**6) == (["a"], 102)


def test_fusion_is_reciprocal_rank_with_id_ties():
    assert fuse([["a", "b"], ["b", "c"]], 60) == ["b", "a", "c"]
    assert fuse([["b"], ["a"]], 60) == ["a", "b"]


def test_paths_are_cut_to_hops_backed_by_returned_passages():
    path = [Hop("A", "R", "X", "p1"), Hop("B", "S", "X", "p2")]
    cands = {"p2": Candidate("p2", 1.0, path)}
    assert supported_paths(["p2"], cands) == [[path[1].to_dict()]]
    assert supported_paths(["p2", "p1"], cands) == [[h.to_dict() for h in path]]


def test_entry_nodes_from_text():
    cat = EntityCatalog({
        e.id: e for e in [
            CatalogEntity(company_id("SO"), "Company", "Southern Company", ("SO",)),
            CatalogEntity(company_id("DUK"), "Company", "Duke Energy", ("DUK",)),
            CatalogEntity("jointventure:sabal-trail", "JointVenture", "Sabal Trail"),
            CatalogEntity("place:florida", "Place", "Florida"),
            CatalogEntity("financialmetric:revenue", "FinancialMetric", "Revenues"),
            CatalogEntity("fiscalyear:fy2023", "FiscalYear", "FY2023"),
            CatalogEntity("fiscalyear:fy2024", "FiscalYear", "FY2024"),
        ]
    })
    e = find_entry_nodes("How did DUK's stake in Sabal Trail Transmission, LLC change from 2022 to 2023?", cat)
    assert e.anchor_tickers == ["DUK"] and e.anchors == [company_id("DUK")]
    assert list(e.concepts) == ["jointventure:sabal-trail"]
    assert e.years == [2022, 2023] and e.year_labels == [2023, 2024]
    assert e.intents == ["HOLDS_STAKE_IN"]
    assert find_entry_nodes("so what happened?", cat).anchor_tickers == []  # tickers are case-sensitive
    assert find_entry_nodes("What did SO report?", cat).anchor_tickers == ["SO"]


def test_offline_callables_feed_generation_and_reject_mislabelling(corpus_file, tmp_path):
    from engine.generation.run import Refused, run
    from engine.hybrid.offline import offline_retrievers

    data = tmp_path / "data" / DS
    frozen = tmp_path / "datasets" / DS / "frozen"
    data.mkdir(parents=True)
    frozen.mkdir(parents=True)
    (data / "corpus.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows().values()))
    (data / "questions.jsonl").write_text(json.dumps({"question_id": "q", "question": Q_FLAT}) + "\n")
    (frozen / "dev_ids.json").write_text('["q"]')

    methods = offline_retrievers("memory", DS, corpus_file)
    assert set(methods) == {"standin_selfgraph_stock", "standin_hybrid", "standin_hybrid_no_walk"}
    for arm, retrieve in methods.items():
        with pytest.raises(Refused, match="matching graph callable"):
            run(split="dev", arm=arm, retrieve=lambda *args: {}, dataset=DS, root=tmp_path)
        kwargs = dict(dataset=DS, root=tmp_path, retrieve=retrieve)
        with pytest.raises(Refused, match="requires arm"):
            run(split="dev", arm=arm.removeprefix("standin_"), **kwargs)
        with pytest.raises(Refused, match="require dev"):
            run(split="test", arm=arm, **kwargs)
        with pytest.raises(Refused, match="different dataset"):
            run(split="dev", arm=arm, retrieve=retrieve, root=tmp_path)
        manifest = run(split="dev", arm=arm, **kwargs)
        assert manifest["stand_in"] and manifest["complete"] and manifest["context_budget"] == 6000
        answer = json.loads((tmp_path / "results" / DS / arm / "answers.jsonl").read_text())
        assert answer["arm"] == arm and answer["dataset"] == DS
        assert answer["passage_ids"] and answer["citations"] == answer["passage_ids"][:2]


def test_table_budget_matches_generation():
    from engine.generation.context import build_context

    passage = rows()[P6]
    text = passage_text(passage)
    assert "  Revenue   " in text
    tokens = estimate_tokens("[P1] " + text)
    assert apply_budget([P6], {P6: text}, 1, tokens - 1) == ([], 0)
    assert apply_budget([P6], {P6: text}, 1, tokens) == ([P6], tokens)
    prompt, shown = build_context("Q", [passage], tokens)
    assert shown == {"P1": P6} and "[P1] " + text in prompt


def test_padded_table_that_fits_is_kept():
    """Whitespace padding does not count: a wide table passage fits by its content, the same for budget and generation."""
    from engine.generation.context import build_context

    passage = dict(rows()[P6], text=("| Revenue" + " " * 20000 + "| 1,234 |\n") * 3)
    text = passage_text(passage)
    tokens = estimate_tokens("[P1] " + text)
    assert tokens < 60 and len(text) > 4 * 6000
    assert apply_budget([P6], {P6: text}, 1, 6000) == ([P6], tokens)
    prompt, shown = build_context("Q", [passage], 6000)
    assert shown == {"P1": P6} and "[P1] " + text in prompt


def test_separator_can_push_second_passage_over_budget():
    from engine.generation.context import build_context

    first, second = rows()[P1], dict(rows()[P6])
    while len(re.sub(r"\s+", " ", "[P2] " + passage_text(second))) % 4:  # whitespace runs count once
        second["text"] += "x"
    texts = {P1: passage_text(first), P6: passage_text(second)}
    limit = estimate_tokens("[P1] " + texts[P1]) + estimate_tokens("[P2] " + texts[P6])
    assert apply_budget([P1, P6], texts, 2, limit)[0] == [P1]
    assert apply_budget([P1, P6], texts, 2, limit + 1) == ([P1, P6], limit + 1)
    prompt, shown = build_context("Q", [first, second], limit + 1)
    assert list(shown.values()) == [P1, P6]
    assert "[P1] " + texts[P1] + "\n\n[P2] " + texts[P6] in prompt


def test_year_targets_the_labels_one_either_side():
    from engine.graph.entry import _years
    known = {2021, 2022, 2023, 2024}
    assert _years("What did Disney report in 2024?", known) == ([2024], [2023, 2024])           # Y-1 and Y; no 2025 label
    assert _years("What did Disney report in 2022?", known) == ([2022], [2021, 2022, 2023])     # Y-1, Y, Y+1
    assert _years("Revenue from 2022 through 2024", known) == ([2022, 2023, 2024], [2021, 2022, 2023, 2024])  # range
    assert _years("Revenue in 2023", {2024}) == ([2023], [2024])                              # only labels present
    assert _years("Revenue in 2023", set()) == ([2023], [2022, 2023, 2024])                   # no known labels: all three
    assert _years("No year here", known) == ([], [])
