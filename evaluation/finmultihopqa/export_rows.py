"""Export the per-question rows of a FinMultiHopQA run, without any text, so that its scores can be replayed.

Evaluator tooling. Reads the raw saved runs (answers.jsonl, which hold generated text and stay private), the judge
label files and the fair retrieval-latency samples, and writes one JSON-lines file per arm and split plus a
MANIFEST.json to --out. A row holds ids, metrics inputs and our settings only:

    question_id, arm, run_arm, split, passage_ids (ranked), input_tokens, output_tokens, latency_ms, cost_usd,
    test split only: citations, answer_blank, judge_label, judge_score,
    where the question was in an arm's fair latency sample: retrieval_latency_ms_fair.

Never written: answer or explanation text, question text, reference answers, judge reasons, passage text, graph
paths. replay_rows.py checks this again when it reads the rows.

    python3 evaluation/finmultihopqa/export_rows.py --results <dir with <run_arm>/answers.jsonl> \\
        --labels <judge labels dir> --latency <dir with <arm>.jsonl> --scores results/finmultihopqa \\
        --manifests results/finmultihopqa/manifests_v2.json --out results/finmultihopqa/rows_v2
"""
import argparse, hashlib, json, sys
from pathlib import Path

ARMS = ["vector", "vector_filtered", "selfgraph_stock", "hybrid", "hybrid_no_walk"]
# split -> (run arm name for an arm, key of manifests_v2.json, committed score files replayed from these rows)
SPLITS = {
    "retrieval": (lambda a: "standin_ret_" + a, "retrieval_split_stage1", ["scores_v2_retrieval.json"]),
    "test": (lambda a: a, "answers_test_split", ["scores_v2_test.json", "scores_v2_test_judged.json"]),
}
COST = ["input_tokens", "output_tokens", "latency_ms", "cost_usd"]


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().split("\n") if line.strip()]


def export(results, labels, latency, scores, manifests, out, measured):
    out.mkdir(parents=True, exist_ok=True)
    fair = {}
    for arm in measured:
        rows = read_jsonl(latency / f"{arm}.jsonl")
        fair[arm] = {r["question_id"]: r["wall_ms"] for r in rows}
    files, judge = {}, None
    for split, (run_arm_of, manifest_key, _) in SPLITS.items():
        for arm in ARMS:
            run_arm = run_arm_of(arm)
            records = read_jsonl(results / run_arm / "answers.jsonl")
            label_data = None
            if split == "test":
                label_data = json.loads((labels / run_arm / "test.json").read_text())
                judge = judge or label_data["judge"]
                if label_data["judge"] != judge:
                    raise SystemExit("arms were judged with different settings")
            lines = []
            for r in records:
                q = r["question_id"]
                row = {"question_id": q, "arm": arm, "run_arm": run_arm, "split": split, "passage_ids": r["passage_ids"]}
                if split == "test":
                    lab = label_data["labels"][q]
                    row.update(citations=r["citations"], answer_blank=not (r.get("answer") or "").strip(),
                               judge_label=lab["label"], judge_score=lab["score"])
                row.update({f: r[f] for f in COST})
                if q in fair.get(arm, {}):
                    row["retrieval_latency_ms_fair"] = fair[arm][q]
                lines.append(json.dumps(row))
            name = f"{arm}_{split}.jsonl"
            data = ("\n".join(lines) + "\n").encode()
            (out / name).write_bytes(data)
            files[name] = {"arm": arm, "run_arm": run_arm, "split": split, "rows": len(lines),
                           "sha256": hashlib.sha256(data).hexdigest()}
    replays = []
    for split, (run_arm_of, manifest_key, outputs) in SPLITS.items():
        for output in outputs:
            committed = json.loads((scores / output).read_text())
            replays.append({"output": output, "split": split, "retrieval_only": committed["retrieval_only"],
                            "labels": "judge" in committed, "arms": list(committed["arms"]),
                            "pairs": [[p["a"], p["b"]] for p in committed["paired"]], "k": committed["k"],
                            "bootstrap_reps": committed["bootstrap"]["reps"], "seed": committed["bootstrap"]["seed"],
                            "require_complete": True, "run_manifests": manifest_key,
                            # The original run's provenance: what a replay cannot recompute from rows (see replay_rows.py).
                            "provenance": {"engine": committed["engine"],
                                           "arms": {arm: {"answers": v["answers"], "answers_sha256": v["answers_sha256"]}
                                                    for arm, v in committed["arms"].items()}}})
    manifest = {
        "about": "Per-question rows of the official FinMultiHopQA v2 run (tag freeze-fmqa-v2). No text: ids, scorer "
                 "inputs and our settings only. Replay: make eval (or python3 evaluation/finmultihopqa/replay_rows.py).",
        "source": {"tag": "freeze-fmqa-v2", "commit": "6193ce5b3b436cbe44d4ed887eecadf4d48c1c49"},
        "run_manifests_file": "results/finmultihopqa/manifests_v2.json",
        "judge": judge,
        "fair_latency": {"seed": 20261213, "samples": {a: len(fair[a]) for a in measured},
                         "not_measured": [a for a in ARMS if a not in measured],
                         "note": "retrieval_latency_ms_fair: wall time of the arm's retrieve call in the fair latency "
                                 "pass (each arm alone, 4-thread cap); only on questions in that arm's sample"},
        "files": files,
        "replays": replays,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--labels", type=Path, required=True)
    ap.add_argument("--latency", type=Path, required=True)
    ap.add_argument("--measured", nargs="+", required=True, help="arms whose fair latency sample passed")
    ap.add_argument("--scores", type=Path, required=True, help="directory of the committed scores_v2_*.json")
    ap.add_argument("--manifests", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    m = export(a.results, a.labels, a.latency, a.scores, a.manifests, a.out, a.measured)
    print(f"wrote {len(m['files'])} files, {sum(f['rows'] for f in m['files'].values()):,} rows to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
