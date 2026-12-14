"""Offline runs: the three arms on a local graph, hybrid arms with the LEXICAL STAND-IN vector.

Output from here is a pipeline check, not an arm result: hybrid here is not the reported hybrid
(it lacks the real vector index), so it writes to .cache/retrieval/offline/, never results/.

    uv run python -m engine.hybrid.offline --store kuzu:<graph> [--top-k 10] [--token-budget 6000]

Questions: the 90 tuning questions only, read by id from frozen/dev_ids.json, and only their `id`
and `question` columns. No answers, hops or gold passages are read.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from engine.extraction.store import ROOT
from engine.generation.context import DEFAULT_CONTEXT_BUDGET
from engine.hybrid.arms import ARMS, make_retriever
from engine.hybrid.runtime import runtime
from engine.hybrid.standin_vector import LexicalStandIn

_vectors: dict[str, LexicalStandIn] = {}


def stand_in_vector(dataset: str, corpus_file: str | None = None) -> LexicalStandIn:
    key = f"{dataset}:{corpus_file}"
    if key not in _vectors:
        _vectors[key] = LexicalStandIn(runtime().corpus(dataset, corpus_file).rows)
    return _vectors[key]


def offline_retrievers(store: str, dataset: str, corpus_file: str | None = None, namespace: str | None = None,
                       *, window_version=None) -> dict:
    vec = stand_in_vector(dataset, corpus_file)
    common = {"store": store, "corpus_file": corpus_file, "namespace": namespace}
    retrievers = {}
    for method in ARMS:
        options = {} if method == "selfgraph_stock" else {"vector": vec, "allow_stand_in": True}
        retrieve = make_retriever(method, window_version=window_version, allow_default_namespace=True, **common, **options)
        retrieve.stand_in = True
        retrieve.arm = "standin_" + method
        retrieve.dataset = dataset
        retrievers[retrieve.arm] = retrieve
    return retrievers


def dev_questions(dataset: str = "finmultihopqa") -> list[tuple[str, str]]:
    import pyarrow.parquet as pq

    ids = json.loads((ROOT / "datasets" / dataset / "frozen" / "dev_ids.json").read_text())
    rows = pq.read_table(ROOT / "data" / dataset / "test.parquet", columns=["id", "question"],
                         filters=[("id", "in", ids)]).to_pylist()
    questions = {row["id"]: row["question"] for row in rows}
    if len(rows) != len(ids) or set(questions) != set(ids):
        raise ValueError("Missing or duplicate dev questions")
    return [(qid, questions[qid]) for qid in ids]


def summarize(rows: list[dict]) -> dict:
    ms = sorted(r["retrieval_ms"] for r in rows)
    return {
        "questions": len(rows),
        "mean_passages": round(statistics.mean(len(r["passage_ids"]) for r in rows), 2),
        "mean_tokens": round(statistics.mean(r["tokens"] for r in rows)),
        "with_graph_paths": sum(1 for r in rows if r["graph_paths"]),
        "mean_graph_paths": round(statistics.mean(len(r["graph_paths"]) for r in rows), 2),
        "max_path_hops": max((len(p) for r in rows for p in r["graph_paths"]), default=0),
        "retrieval_ms_median": round(statistics.median(ms), 1),
        "retrieval_ms_p95": ms[min(len(ms) - 1, int(0.95 * len(ms)))],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", required=True, help="memory or kuzu:<path> (hydradb works too)")
    ap.add_argument("--dataset", default="finmultihopqa")
    ap.add_argument("--corpus", help="corpus.jsonl used to build this graph")
    ap.add_argument("--namespace", help="graph namespace, default the dataset")
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--token-budget", type=int, default=DEFAULT_CONTEXT_BUDGET)
    ap.add_argument("--limit", type=int, help="first N tuning questions only")
    ap.add_argument("--out", help="default .cache/retrieval/offline")
    args = ap.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        ap.error("--limit must be positive")
    if args.token_budget < 1 or args.top_k < 1:
        ap.error("--token-budget and --top-k must be positive")

    questions = dev_questions(args.dataset)[: args.limit]
    arms = offline_retrievers(args.store, args.dataset, corpus_file=args.corpus, namespace=args.namespace)
    out = Path(args.out) if args.out else ROOT / ".cache" / "retrieval" / "offline" / args.dataset
    out.mkdir(parents=True, exist_ok=True)
    results: dict[str, list[dict]] = {}
    for name, retrieve in arms.items():
        rows = []
        for qid, question in questions:
            res = retrieve(question, args.dataset, args.top_k, args.token_budget)
            rows.append({"question_id": qid, "arm": name, "dataset": args.dataset, **res})
        results[name] = rows
        with open(out / f"{name}.jsonl", "w") as f:
            for row in rows:
                slim = {k: v for k, v in row.items() if k != "passages"}  # benchmark text stays out of files
                f.write(json.dumps(slim) + "\n")

    walk, flat = results["standin_hybrid"], results["standin_hybrid_no_walk"]
    jacc = [
        len(set(a["passage_ids"]) & set(b["passage_ids"])) / max(len(set(a["passage_ids"]) | set(b["passage_ids"])), 1)
        for a, b in zip(walk, flat)
    ]
    summary = {
        "dataset": args.dataset,
        "store": args.store,
        "namespace": args.namespace or args.dataset,
        "top_k": args.top_k,
        "token_budget": args.token_budget,
        "note": "pipeline check on a stand-in graph with a lexical stand-in vector; no recall is measured here",
        "arms": {name: summarize(rows) for name, rows in results.items()},
        "hybrid_vs_no_walk": {
            "identical_lists": sum(1 for a, b in zip(walk, flat) if a["passage_ids"] == b["passage_ids"]),
            "mean_jaccard": round(statistics.mean(jacc), 3),
        },
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
