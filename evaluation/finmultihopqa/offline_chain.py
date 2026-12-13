"""Run with make test-offline-chain. Only local dev data and disposable outputs."""
import argparse
import hashlib
import json
import runpy
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app import create_app
from datasets.finmultihopqa.pilot_sample import select
from engine.generation.context import build_context, estimate_tokens, passage_text
from engine.generation.run import cached_retrieve, run
from engine.hybrid.offline import dev_questions, offline_retrievers
from engine.hybrid.runtime import runtime

DS = "finmultihopqa"
ARMS = ["standin_selfgraph_stock", "standin_hybrid", "standin_hybrid_no_walk"]
HERE = Path(__file__).resolve().parent


def prepare(root, full):
    data = root / "data" / DS
    data.mkdir(parents=True)
    frozen = Path("datasets") / DS / "frozen"
    (root / frozen).mkdir(parents=True)
    questions = dev_questions()
    assert len(questions) == 90
    (root / frozen / "dev_ids.json").write_text(json.dumps([q for q, _ in questions]))
    (data / "questions.jsonl").write_text("".join(
        json.dumps(dict(question_id=q, question=text)) + "\n" for q, text in questions))
    corpus = Path("data") / DS / "corpus.jsonl"
    manifest = json.loads((frozen / "manifest.json").read_text())
    assert hashlib.sha256(corpus.read_bytes()).hexdigest() == manifest["corpus_sha256"]
    rows = list(map(json.loads, corpus.read_text().splitlines()))
    sample = select(rows)
    ids = sample["passage_ids"]
    assert len(set(ids)) == len(ids) == 50
    (root / "sample.json").write_text(json.dumps(sample))
    selected = [row for row in rows if full or row["passage_id"] in ids]
    assert len(selected) == (2143 if full else 50)
    path = data / "corpus.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in selected))
    return path


def generate(root, full):
    corpus = prepare(root, full)
    store = "kuzu:" + str(root / "graph.kuzu")
    subprocess.run([sys.executable, "-m", "engine.extraction.pilot", "--stand-in",
                    "--store", store, "--corpus", str(corpus),
                    "--ids", "all" if full else str(root / "sample.json"),
                    "--max-usd", "200" if full else "2", "--cache-dir", str(root / "cache"),
                    "--out", str(root / "pilot")], check=True, stdout=subprocess.DEVNULL)
    report = json.loads((root / "pilot/report.json").read_text())
    assert report["mode"] == "stand-in" and report["completion"]["extraction_complete"]
    assert report["completion"]["passages_complete"] == (2143 if full else 50)
    print("Extraction complete", report["pieces_by_status"], flush=True)
    try:
        arms = offline_retrievers(store, DS, str(corpus))
        assert set(arms) == set(ARMS)
        for arm, retrieve in arms.items():
            manifest = run(split="dev", arm=arm, retrieve=retrieve, root=root, log=lambda *_: None)
            assert manifest["complete"] and manifest["stand_in"]
            print(arm, manifest["counts"], flush=True)
    finally:
        runtime().close()


def evaluate(root):
    # Keep evaluator inputs and private labels outside generation and backend data paths.
    sys.path.insert(0, str(HERE))
    try:
        judge = runpy.run_path(str(HERE / "judge.py"))
    finally:
        sys.path.pop(0)
    result = root / "results" / DS
    args = SimpleNamespace(arms=ARMS, split="dev", frozen_dir=judge["score"].FROZEN,
                           results_dir=result, seed=20261213, live=False, cap_usd=Decimal(0))
    labels = judge["run"](args, judge["StandIn"](), root=root / "private")
    subprocess.run([sys.executable, str(HERE / "score.py"), "--split", "dev", "--require-complete",
                    "--results-dir", result, "--labels-dir", labels, "--out", result / "offline.json",
                    "--per-question", root / "rows.jsonl", *ARMS], check=True, stdout=subprocess.DEVNULL)


def read_rows(path):
    return list(map(json.loads, path.read_text().splitlines()))


def verify(root):
    data = root / "data" / DS
    result = root / "results" / DS
    questions = {r["question_id"]: r["question"] for r in read_rows(data / "questions.jsonl")}
    corpus = {r["passage_id"]: r for r in read_rows(data / "corpus.jsonl")}
    score = json.loads((result / "offline.json").read_text())
    assert len(score["paired"]) == 3 and score["judge"]["model"] == "offline"
    assert len(read_rows(root / "rows.jsonl")) == 270
    answers = {}
    for arm in ARMS:
        manifest = json.loads((result / arm / "manifest.json").read_text())
        assert manifest["complete"] and manifest["stand_in"] and manifest["context_budget"] == 6000
        assert not manifest["counts"]["failed"] and manifest["this_run"]["paid_usd"] == 0
        rows = read_rows(result / arm / "answers.jsonl")
        assert [r["question_id"] for r in rows] == list(questions)
        answers[arm] = {r["question_id"]: r for r in rows}
        replay = cached_retrieve(None, root / ".cache/retrieval" / DS / arm, False)
        for row in rows:
            assert row["dataset"] == DS and row["arm"] == arm and row["answer"].startswith("[stand-in]")
            question = questions[row["question_id"]]
            ret = replay(question, DS, manifest["top_k"], 6000)
            ids = ret["passage_ids"]
            assert ids == row["passage_ids"] and set(row["citations"]) <= set(ids)
            assert all(h["passage_id"] in ids for path in row["graph_paths"] for h in path)
            passages = [corpus[pid] for pid in ids]
            blocks = [f"[P{i}] {passage_text(p)}" for i, p in enumerate(passages, 1)]
            cost = sum(estimate_tokens(("\n\n" if i else "") + block) for i, block in enumerate(blocks))
            assert cost == ret["tokens"] <= 6000
            context, shown = build_context(question, passages, 6000)
            assert list(shown.values()) == ids and "\n\n".join(blocks) in context
        print(arm, len(rows), "answers with paths", sum(bool(r["graph_paths"]) for r in rows))

    with TestClient(create_app(root=root)) as client:
        def get(route, **kwargs):
            res = client.get("/" + route, params={"dataset": DS, **kwargs})
            res.raise_for_status()
            return res.json()

        assert get("benchmarks")["placeholder"]
        summary = get("benchmarks", name="offline")
        assert summary["placeholder"] and summary["result"]["paired"] == score["paired"]
        for q in questions:
            payload = get("compare", question_id=q)
            assert payload["placeholder"] and payload["question"] == questions[q] and not payload["missing_arms"]
            assert {r["arm"]: r for r in payload["answers"]} == {a: answers[a][q] for a in ARMS}
        for arm in ARMS:
            pid = next(p for r in answers[arm].values() for p in r["citations"])
            assert get("evidence", passage_id=pid)["passage"] == corpus[pid]
    print("Readback passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="use all 2,143 passages instead of 50")
    options = parser.parse_args()
    if not __debug__:
        parser.error("assertions must be enabled")
    with TemporaryDirectory() as temp:
        base = Path(temp)
        generate(base, options.full)
        evaluate(base)
        verify(base)
