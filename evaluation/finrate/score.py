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
# The plan's Fin-RATE question: does structured retrieval cut wrong-company and wrong-year evidence? Each rate is the
# share of passages (in context, or cited by the answer) that come from a company the question's evidence does not
# involve, or from an evidence company but a different filing (another publication date or form: the wrong-year case,
# since Fin-RATE gives filing dates, not fiscal years). Lower is better. 0 when there are no passages to judge.
ERROR_METRICS = {"context_wrong_company": "mean", "context_wrong_filing": "mean",
                 "cited_wrong_company": "mean", "cited_wrong_filing": "mean"}
CORPUS = ROOT / "data/finrate/corpus.jsonl"


def corpus_meta(path=CORPUS):
    """passage_id -> (company, filing_date, filing_type) from the frozen corpus, or None when it is not built.
    The corpus must match the freeze; only the evaluator reads it."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != json.loads((FROZEN / "manifest.json").read_bytes())["corpus_sha256"]:
        raise ValueError("data/finrate/corpus.jsonl does not match the frozen corpus_sha256")
    meta = {}
    for line in data.splitlines():
        row = json.loads(line)
        meta[row["passage_id"]] = (row["company"], row["filing_date"], row["filing_type"])
    return meta


def error_rates(gold_ids, record, meta, k=10):
    """Wrong-company and wrong-filing shares of the context and of the citations. Passages without metadata are
    left out. A missing record has no passages, so it scores 0 here; recall already counts it as a miss."""
    gold = [meta[p] for p in gold_ids if p in meta]
    companies, filings = {g[0] for g in gold}, set(gold)

    def rates(ids):
        known = [meta[p] for p in ids if p in meta]
        if not known:
            return 0.0, 0.0
        wrong_company = sum(m[0] not in companies for m in known)
        wrong_filing = sum(m[0] in companies and m not in filings for m in known)
        return wrong_company / len(known), wrong_filing / len(known)

    context = rates((record["passage_ids"] if record else [])[:k])
    cited = rates(record["citations"] if record else [])
    return {"context_wrong_company": context[0], "context_wrong_filing": context[1],
            "cited_wrong_company": cited[0], "cited_wrong_filing": cited[1]}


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


def load(path, arm, wanted, window_version=None):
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
            if record.get("window_version") != window_version:
                raise ValueError("window version mismatch")
            if window_version:
                by_parent = dict(zip(record["passage_ids"], record["window_ids"], strict=True))
                if len(by_parent) != len(record["passage_ids"]) or any(
                    not re.fullmatch(re.escape(pid) + r"@[0-9]+:[0-9]+", wid)
                    for pid, wid in by_parent.items()
                ) or any(pid not in by_parent for pid in record["citations"]) or (
                    record["citation_window_ids"] != [by_parent[pid] for pid in record["citations"]]
                ):
                    raise ValueError("invalid window audit mapping")
            for key in shared.COST_FIELDS:
                n = record[key]
                if type(n) not in (float, int) or not math.isfinite(n) or n < 0:
                    raise ValueError(f"invalid {key}")
            records[qid] = record
    return records


def score(split, arms, results=RESULTS, labels=None, dr_only=False, window_version=None, meta=...):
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
    if window_version is not None:
        from engine.hybrid.finrate_windows import validate

        validate("finrate", window_version)
        report["window_version"] = window_version
        results = results / window_version / split
    rows = {}
    meta = corpus_meta() if meta is ... else meta
    kinds = {**METRICS, **(ERROR_METRICS if meta else {}), **(shared.ANSWER_METRICS if labels else {})}
    report["error_metrics"] = ("wrong-company and wrong-filing shares of context and citations; lower is better"
                               if meta else "not computed: data/finrate/corpus.jsonl is not built")
    for arm in arms:
        records = load(results / arm / "answers.jsonl", arm, set(ids), window_version)
        rows[arm] = {q: shared.score_question(q, gold[q], records.get(q), k=10) for q in ids}
        if meta:
            for q, row in rows[arm].items():
                row["values"].update(error_rates(gold[q], records.get(q), meta))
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
    return explorer_layout(report, arms, len(ids))


def explorer_layout(report, arms, questions):
    """Also give the report the layout the API and the benchmark explorer read for every dataset (arms -> overall
    and by task, paired as a list), built from the groups above. Nothing is recomputed."""
    groups, tasks = report["groups"], [t for t in report["groups"] if t != "all"]
    report.update(population=("SUPPLEMENTARY " + report["split"]), questions=questions, retrieval_only=False, arms={}, paired=[])
    for arm in arms:
        missing = groups["all"]["arms"][arm]["missing"]
        report["arms"][arm] = {"records": questions - missing, "missing": missing, "complete": not missing,
                               "overall": groups["all"]["arms"][arm],
                               "by": {"task": {t: groups[t]["arms"][arm] for t in tasks}}}
    for a, b in combinations(arms, 2):
        name = f"{a} - {b}"
        report["paired"].append({"a": a, "b": b, "overall": groups["all"]["paired"][name],
                                 "by": {"task": {t: groups[t]["paired"][name] for t in tasks}}})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=["dev", "retrieval", "test"])
    parser.add_argument("arms", nargs="+")
    parser.add_argument("--labels", type=Path, help="saved judge labels directory")
    parser.add_argument("--dr-only", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--window-version", help="opt in to supplementary versioned results")
    args = parser.parse_args()
    result = score(args.split, args.arms, labels=args.labels, dr_only=args.dr_only, window_version=args.window_version)
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
