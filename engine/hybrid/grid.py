"""Dev-only grid of hybrid's fusion modes, each compared with its vector list alone.

    uv run python -m engine.hybrid.grid --store kuzu:.cache/graph/finmultihopqa-sub.kuzu

The 90 tuning questions (frozen/dev_ids.json) and nothing else: the script refuses any other split.
For each question it computes, once, the graph candidates (walk on and off) and three vector lists
(dense, filtered, BM25, from engine/vector). Every setting is then a pure re-fusion of those lists
(engine/hybrid/fusion.py), cut by the shared budget rule, and scored by evaluation/finmultihopqa/score.py
in retrieval-only mode, paired against the same vector list alone with the paired bootstrap.

Settings per vector list:
    base                          the vector list alone (the comparison)
    rrf  graph_k in {5, 50}       hybrid's current fusion (50 is the arm's default)
    rescore lift in {2, 5, 10} x support in {any, bridge}
    bridge-insert slots in {1, 2, 3} (lift 5, support any)
each with the walk on (hybrid) and off (hybrid_no_walk).

Writes grid.json and grid.md to --out (default .cache/grid/<store name>/), and per-setting answer
records under --out/results/ so the scorer can read them. Nothing is written under results/.

Evaluator code: scoring reads the gold passages. The retrieval itself sees question text only.
A stand-in graph (a path containing "standin") is labelled as such everywhere: its numbers check the
pipeline and are not evidence about the real graph.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import replace
from pathlib import Path

from engine.extraction.store import ROOT
from engine.generation.context import DEFAULT_CONTEXT_BUDGET
from engine.graph.entry import find_entry_nodes
from engine.graph.walk import WalkParams, graph_candidates
from engine.hybrid.arms import HYBRID, graph_support
from engine.hybrid.budget import apply_budget
from engine.hybrid.fusion import fuse
from engine.hybrid.runtime import runtime
from engine.hybrid.vector import ranked_passages

DATASET = "finmultihopqa"
LISTS = ("dense", "filtered", "bm25")


_bm25: dict[str, tuple] = {}


def search_bm25(query: str, dataset: str, k: int) -> list[tuple[str, float]]:
    """BM25 alone: the keyword half of vector_filtered, without filter or reranker. It uses engine/vector's own
    chunking and BM25 over the same chunks, built here without the embeddings, so it runs where the dense index
    has not been built; each passage is scored by its best chunk, as in engine.vector."""
    import numpy as np
    from engine.vector.index import BM25, chunk_corpus, corpus_path, read_corpus
    if dataset not in _bm25:
        chunks = chunk_corpus(read_corpus(corpus_path(dataset)))
        _bm25[dataset] = (chunks, BM25([c.text for c in chunks]))
    chunks, bm25 = _bm25[dataset]
    scores = bm25.scores(query)
    idx = np.flatnonzero(scores > 0)
    order = idx[np.lexsort((idx, -scores[idx]))]
    best: dict[str, float] = {}
    for i in order:
        pid = chunks[int(i)].passage_id
        if pid not in best:
            best[pid] = float(scores[i])
            if len(best) >= k:
                break
    return list(best.items())


def available_lists(dataset: str, wanted) -> list[str]:
    """The vector lists that can run here. Dense and filtered need engine/vector's built embeddings."""
    from engine.vector.index import index_dir
    have_dense = (index_dir(dataset) / "embeddings.npy").is_file()
    return [name for name in wanted if name == "bm25" or have_dense]


def vector_search(name: str):
    import engine.vector as v
    return {"dense": v.search, "filtered": v.search_filtered, "bm25": search_bm25}[name]


def settings() -> list[dict]:
    """Every fusion setting of the grid, as {name, fusion, walk, graph_k, lift, support, insert_slots}."""
    out = []
    for walk in (True, False):
        tag = "walk" if walk else "nowalk"
        for graph_k in (5, 50):
            out.append({"name": f"rrf_k{graph_k}_{tag}", "fusion": "rrf", "walk": walk, "graph_k": graph_k})
        for lift in (2, 5, 10):
            for support in ("any", "bridge"):
                out.append({"name": f"rescore_l{lift}_{support}_{tag}", "fusion": "rescore", "walk": walk, "lift": lift,
                            "support": support})
        for slots in (1, 2, 3):
            out.append({"name": f"bridge_insert_s{slots}_{tag}", "fusion": "bridge-insert", "walk": walk, "lift": 5,
                        "support": "any", "insert_slots": slots})
    return out


def dev_questions(root: Path, dataset: str) -> list[tuple[str, str]]:
    """(id, text) of the tuning questions only, from data/<dataset>/questions.jsonl."""
    ids = json.loads((root / "datasets" / dataset / "frozen" / "dev_ids.json").read_text())
    path = root / "data" / dataset / "questions.jsonl"
    if not path.is_file():
        raise SystemExit(f"missing {path}: run `make questions` first")
    text = {r["question_id"]: r["question"] for r in map(json.loads, (l for l in path.read_text().split("\n") if l.strip()))}
    missing = [q for q in ids if q not in text]
    if missing:
        raise SystemExit(f"{len(missing)} tuning questions have no text in {path}")
    return [(q, text[q]) for q in ids]


def collect(store: str, dataset: str, questions, lists, namespace=None, vector_k=HYBRID.vector_k, log=print) -> dict:
    """Per question: graph candidates (walk on, off) and each vector list. Retrieval sees question text only."""
    rt = runtime()
    corpus = rt.corpus(dataset)
    params = {True: HYBRID.walk, False: HYBRID.walk.without_walk()}
    data = {}

    async def graph_side(question):
        graph = await rt.graph(store, dataset, namespace)
        catalog = await rt.catalog(store, dataset, namespace)
        entries = find_entry_nodes(question, catalog)
        out = {}
        for walk, p in params.items():
            out[walk] = await graph_candidates(graph, question, entries, catalog, corpus.meta, p)
        return out

    cache = vector_cache(dataset, vector_k)
    cached = json.loads(cache.read_text()) if cache.is_file() else {}
    started = time.perf_counter()
    for n, (qid, question) in enumerate(questions, 1):
        cands = rt.run(graph_side(question))
        vectors = {}
        for name in lists:
            if qid not in cached.get(name, {}):
                cached.setdefault(name, {})[qid] = [p for p in ranked_passages(vector_search(name), question, dataset, vector_k)
                                                    if p in corpus.texts]
            vectors[name] = cached[name][qid]
        data[qid] = {"graph": {walk: graph_support(c) for walk, c in cands.items()}, "vector": vectors}
        if n % 10 == 0 or n == len(questions):
            log(f"  {n}/{len(questions)} questions collected ({time.perf_counter() - started:.0f} s)")
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(cached))
    return data


def vector_cache(dataset: str, vector_k: int) -> Path:
    """Where the vector lists are kept between grid runs. Keyed by the corpus, the index build and the search code,
    so a rebuilt index or changed search never reuses an old list. Retrieval output only: question ids and passage ids."""
    import hashlib
    from engine.vector.index import corpus_path, index_dir
    meta = index_dir(dataset) / "meta.json"
    parts = [hashlib.sha256(corpus_path(dataset).read_bytes()).hexdigest(), meta.read_text() if meta.is_file() else "no index",
             hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
             hashlib.sha256((Path(__file__).resolve().parents[1] / "vector" / "__init__.py").read_bytes()).hexdigest(), str(vector_k)]
    key = hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
    return ROOT / ".cache" / "grid" / "vector-lists" / f"{dataset}-{key}.json"


def write_arm(out: Path, arm: str, dataset: str, rows: dict) -> None:
    d = out / "results" / dataset / arm
    d.mkdir(parents=True, exist_ok=True)
    (d / "answers.jsonl").write_text("".join(json.dumps({
        "question_id": q, "dataset": dataset, "arm": arm, "answer": "", "explanation": "", "citations": [],
        "passage_ids": ids, "graph_paths": [], "cost_usd": 0, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0}) + "\n"
        for q, ids in rows.items()))


def run_grid(store: str, *, dataset=DATASET, lists=LISTS, top_k=10, token_budget=DEFAULT_CONTEXT_BUDGET, out=None, namespace=None,
             bootstrap_reps=2000, root=ROOT, log=print, data=None, texts=None) -> dict:
    root = Path(root)
    stand_in = "standin" in store
    out = Path(out) if out else root / ".cache" / "grid" / Path(store.split(":", 1)[-1]).stem
    questions = dev_questions(root, dataset)
    sys.path.insert(0, str(ROOT / "evaluation" / dataset))  # the scorer is code: it comes from this checkout
    import score as S                                                   # evaluator: reads gold, after retrieval is done
    if data is None:
        log(f"collecting graph candidates and vector lists for {len(questions)} tuning questions from {store}")
        data = collect(store, dataset, questions, lists, namespace, log=log)
    reached = sum(1 for d in data.values() if any(d["graph"][w] for w in d["graph"]))
    if not reached:
        raise SystemExit(f"the graph returned no candidate for any of the {len(data)} questions: wrong store or namespace? "
                         f"(namespace {namespace or dataset!r}). Every setting would equal its vector list, so nothing is reported.")
    texts = texts if texts is not None else runtime().corpus(dataset).texts
    arms, pairs, meta = [], [], {}
    for name in lists:
        base = f"{name}__base"
        write_arm(out, base, dataset, {q: apply_budget(d["vector"][name], texts, top_k, token_budget)[0] for q, d in data.items()})
        arms.append(base)
        meta[base] = {"list": name, "setting": "base", "fusion": "none"}
        for s in settings():
            cfg = replace(HYBRID, **{k: v for k, v in s.items() if k not in ("name", "walk")})
            arm = f"{name}__{s['name']}"
            write_arm(out, arm, dataset, {q: apply_budget(fuse(cfg.fusion, d["vector"][name], d["graph"][s["walk"]], graph_k=cfg.graph_k,
                                                               rrf_k=cfg.rrf_k, lift=cfg.lift, support=cfg.support, top_k=top_k,
                                                               insert_slots=cfg.insert_slots), texts, top_k, token_budget)[0]
                                          for q, d in data.items()})
            arms.append(arm)
            pairs.append((arm, base))
            meta[arm] = {"list": name, "setting": s["name"], **{k: v for k, v in s.items() if k != "name"}}
    result, _ = S.score("dev", arms, out / "results" / dataset, root / "datasets" / dataset / "frozen", top_k, retrieval_only=True,
                        pairs=pairs, bootstrap_reps=bootstrap_reps)
    table = []
    for arm in arms:
        m = result["arms"][arm]["overall"]["metrics"]
        row = {"arm": arm, **meta[arm], "recall": m["recall"]["mean"], "chain": m["chain"]["mean"], "mrr": m["mrr"]["mean"]}
        if meta[arm]["setting"] != "base":
            cmp = next(p for p in result["paired"] if p["a"] == arm)["overall"]["metrics"]
            for f in ("recall", "chain", "mrr"):
                row[f"d_{f}"] = cmp[f]["mean_diff"]
                row[f"d_{f}_ci"] = cmp[f].get("bootstrap_ci95")
                row[f"d_{f}_p"] = cmp[f]["p"]
        table.append(row)
    graph_reach = {w: sum(1 for d in data.values() if d["graph"][w]) for w in (True, False)}
    bridges = {w: sum(sum(g.bridge for g in d["graph"][w]) for d in data.values()) for w in (True, False)}
    report = {"store": store, "stand_in": stand_in, "split": "dev", "questions": len(data), "top_k": top_k, "token_budget": token_budget,
              "bootstrap": result["bootstrap"], "graph": {"questions_with_candidates": {"walk": graph_reach[True], "nowalk": graph_reach[False]},
                                                         "bridge_candidates": {"walk": bridges[True], "nowalk": bridges[False]}},
              "note": ("STAND-IN GRAPH: a pipeline check, not evidence about the real graph." if stand_in else
                       "Tuning questions only; not reported numbers."), "rows": table}
    out.mkdir(parents=True, exist_ok=True)
    (out / "grid.json").write_text(json.dumps(report, indent=1) + "\n")
    (out / "grid.md").write_text(render(report) + "\n")
    return report


def render(report: dict) -> str:
    def delta(row, f):
        if f"d_{f}" not in row:
            return ""
        ci, p = row[f"d_{f}_ci"], row[f"d_{f}_p"]
        mark = "*" if p < 0.05 else ""
        return f"{row[f'd_{f}']:+.3f}{mark} [{ci[0]:+.3f}, {ci[1]:+.3f}]" if ci else f"{row[f'd_{f}']:+.3f}{mark}"
    lines = [f"# Hybrid fusion grid: {report['questions']} tuning questions, {report['store']}", "",
             f"**{report['note']}**", "",
             f"Recall@{report['top_k']}, whole chain and MRR under a {report['token_budget']:,}-token budget. Deltas are the setting minus "
             f"its vector list alone on the same questions, with the paired bootstrap 95% interval "
             f"({report['bootstrap']['reps']:,} resamples, seed {report['bootstrap']['seed']}); * marks p < 0.05 (paired sign-flip test).", "",
             f"Graph: questions with any candidate {report['graph']['questions_with_candidates']}; bridge candidates in total "
             f"{report['graph']['bridge_candidates']}.", "",
             "| list | setting | Recall@10 | Δ recall | whole chain | Δ chain | MRR | Δ MRR |", "|---|---|---|---|---|---|---|---|"]
    for row in report["rows"]:
        base = row["setting"] == "base"
        lines.append(f"| {row['list']} | {'**alone**' if base else row['setting']} | {row['recall']:.3f} | {delta(row, 'recall')} | "
                     f"{row['chain']:.3f} | {delta(row, 'chain')} | {row['mrr']:.3f} | {delta(row, 'mrr')} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", required=True, help="kuzu:<path>, hydradb or memory")
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--namespace", help="graph namespace, default the dataset")
    ap.add_argument("--lists", nargs="+", choices=LISTS, default=list(LISTS))
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--token-budget", type=int, default=DEFAULT_CONTEXT_BUDGET)
    ap.add_argument("--bootstrap-reps", type=int, default=2000)
    ap.add_argument("--out", type=Path, help="default .cache/grid/<graph name>/")
    args = ap.parse_args(argv)
    if args.store.startswith("kuzu:") and not Path(args.store[5:]).exists():
        ap.error(f"no graph at {args.store[5:]}")
    if not args.namespace and "standin" not in args.store and args.store != "memory":
        ap.error("--namespace is required for a real graph: name the namespace it was written under (see its ingest manifest). "
                 "Opening the wrong one returns an empty graph.")
    lists = available_lists(args.dataset, args.lists)
    skipped = [name for name in args.lists if name not in lists]
    if skipped:
        print(f"skipping {', '.join(skipped)}: no dense index; build it with `make vector-index` (local model, no spend)", file=sys.stderr)
    if not lists:
        ap.error("no vector list can run")
    try:
        report = run_grid(args.store, dataset=args.dataset, lists=lists, top_k=args.top_k, token_budget=args.token_budget,
                          out=args.out, namespace=args.namespace, bootstrap_reps=args.bootstrap_reps)
    finally:
        runtime().close()
    print(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
