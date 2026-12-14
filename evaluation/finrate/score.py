"""SUPPLEMENTARY Fin-RATE. Score saved records offline, keeping gold inside the evaluator."""
import argparse
import hashlib
import json
import math
import re
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # -I excludes the project. Never import from the data directory.
from evaluation.finmultihopqa import score as shared

FROZEN = ROOT / "datasets/finrate/frozen"
RESULTS = ROOT / "results/finrate"
METRICS = {"recall": "mean", "chain": "binary", "mrr": "mean", **shared.CITATION_METRICS}


def population(split, dr_only=False):
    manifest = json.loads((FROZEN / "manifest.json").read_bytes())

    def read(name):
        data = (FROZEN / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["frozen_sha256"][name]:
            raise ValueError(f"frozen checksum mismatch: {name}")
        return json.loads(data)

    tasks = read("tasks.json")
    ids = [q for q in read(split + "_ids.json") if not dr_only or tasks[q] == "DR-QA"]
    return ids, tasks, read("gold_passages.json")


def load(path, arm, wanted):
    records = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            qid = record["question_id"]
            if qid not in wanted or qid in records:
                raise ValueError("duplicate or out-of-split question")
            if record["dataset"] != "finrate" or record["arm"] != arm:
                raise ValueError("wrong dataset or arm")
            for key in ("passage_ids", "citations"):
                ids = record[key]
                if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                    raise ValueError(f"invalid {key}")
            for key in shared.COST_FIELDS:
                n = record[key]
                if type(n) not in (float, int) or not math.isfinite(n) or n < 0:
                    raise ValueError(f"invalid {key}")
            records[qid] = record
    return records


def score(split, arms, results=RESULTS, labels=None, dr_only=False):
    ids, tasks, gold = population(split, dr_only)
    if not arms or len(set(arms)) != len(arms) or not all(re.fullmatch("[a-z0-9_]{1,64}", a) for a in arms):
        raise ValueError("expected distinct arm names")
    standin = [a == "standin" or a.startswith("standin_") for a in arms]
    if any(standin) and not all(standin):
        raise ValueError("cannot compare stand-ins with benchmark arms")
    report = {"dataset": "finrate", "status": "SUPPLEMENTARY — no official test split",
              "split": split, "pipeline_check": all(standin), "k": 10,
              "bootstrap_reps": shared.BOOTSTRAP_REPS, "bootstrap_seed": shared.BOOTSTRAP_SEED,
              "groups": {}}
    rows = {}
    kinds = {**METRICS, **(shared.ANSWER_METRICS if labels else {})}
    for arm in arms:
        records = load(results / arm / "answers.jsonl", arm, set(ids))
        rows[arm] = {q: shared.score_question(q, gold[q], records.get(q), k=10) for q in ids}
        if labels:
            shared.apply_labels(labels, report, arm, records, rows[arm])
    for task in ["all", *sorted({tasks[q] for q in ids})]:
        subset = [q for q in ids if task == "all" or tasks[q] == task]
        group = {a: [rows[a][q] for q in subset] for a in arms}
        summaries = {a: shared.summarize(group[a], kinds) for a in arms}
        for arm in arms:
            summaries[arm]["missing"] = sum(not row["present"] for row in group[arm])
        comparisons = {
            f"{a} - {b}": shared.compare(group[a], group[b], kinds, shared.BOOTSTRAP_REPS,
                                          f"{shared.BOOTSTRAP_SEED}|finrate|{split}|{task}|{a}|{b}")
            for a, b in combinations(arms, 2)
        }
        report["groups"][task] = {"arms": summaries, "paired": comparisons}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=["dev", "retrieval", "test"])
    parser.add_argument("arms", nargs="+")
    parser.add_argument("--labels", type=Path, help="saved judge labels directory")
    parser.add_argument("--dr-only", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = score(args.split, args.arms, labels=args.labels, dr_only=args.dr_only)
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
