"""Supplementary Fin-RATE freeze. Read only pinned data files, never repository code from the release."""
import argparse
import hashlib
import json
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/finrate"
FROZEN = ROOT / "datasets/finrate/frozen"
REVISION = "284b1b4f6cd1e58574f1f1d17c29b35c6aa72cce"
SHA = {
    "corpus/corpus.zip": "6aac4e7f0751275d14c4eda26516d9921dae2430942a7e1fb910451a26192fd0",
    "qa/DR-QA.json": "c64edbb1c82ae9d28d03788826c6325866168872fcd2359eee70e8be31d462e7",
    "qa/EC-QA.json": "db627beea5bb5ee508bd1ef98ca8818bbd712d9b26c6cb98d2586605e8208cb4",
    "qa/LT-QA.json": "4d34b7a96d890aee89f4f31abb64b19dc69885c6412cbe7274592bcab2c262b1",
}
COMPANIES = ["FIGS", "PSX", "RL", "VFC", "VLO"]
COUNTS = {"DR-QA": 257, "EC-QA": 148, "LT-QA": 381}
SEED = 20261214


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def lines(rows):
    return b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode() for row in rows)


def passages(rows):
    """Choose companies before consulting any questions. Titles need not be unique."""
    seen = set()
    corpus = {}
    for row in rows:
        pid, title = row["_id"], row["title"]
        if not pid or pid in seen:
            raise ValueError("duplicate or empty source ID")
        seen.add(pid)
        company, filed, form, _ = title.split("_", 3)
        if company in COMPANIES:
            corpus[pid] = dict(dataset="finrate", passage_id=pid, company=company,
                               filing_date=date.fromisoformat(filed).isoformat(), filing_type=form,
                               fiscal_year=None, section=title, text=row["text"], source_url=None)
    return corpus, seen


def covered(tasks, corpus, source_ids):
    questions, gold, labels = {}, {}, {}
    seen = set()
    for task, items in tasks.items():
        for item in items:
            qid = item["q_id"]
            refs = [item["doc_id"]] if task == "DR-QA" else item["doc_ids"]
            if not qid or qid in seen or not refs or len(set(refs)) != len(refs) or set(refs) - source_ids:
                raise ValueError(f"invalid ID or evidence in {task}")
            seen.add(qid)
            if all(pid in corpus for pid in refs):
                questions[qid] = dict(question_id=qid, question=item["question"])
                gold[qid] = refs
                labels[qid] = task
    return questions, gold, labels


def splits(labels):
    dev = set()
    for task in sorted(set(labels.values())):
        ids = sorted((q for q in labels if labels[q] == task), key=lambda q: digest(f"{SEED}:{q}".encode()))
        dev.update(ids[:(len(ids) + 10) // 20])
    report = sorted(set(labels) - dev)
    return {"dev": sorted(dev), "retrieval": report, "test": [q for q in report if labels[q] == "DR-QA"]}


def build(raw):
    for name, expected in SHA.items():
        if digest((raw / name).read_bytes()) != expected:
            raise ValueError(f"wrong input checksum: {name}")
    with zipfile.ZipFile(raw / "corpus/corpus.zip") as archive, archive.open("corpus.jsonl") as stream:
        corpus, source_ids = passages(map(json.loads, stream))
    tasks = {task: json.loads((raw / f"qa/{task}.json").read_bytes()) for task in COUNTS}
    questions, gold, labels = covered(tasks, corpus, source_ids)
    groups = {(p["company"], p["filing_date"], p["filing_type"]) for p in corpus.values()}
    if (len(groups), len(corpus), Counter(labels.values())) != (187, 1863, COUNTS):
        raise ValueError("unexpected supplementary slice")
    populations = splits(labels)
    outputs = {"corpus.jsonl": lines(corpus.values()), "questions.jsonl": lines(questions.values())}
    files = {"companies.json": encode(COMPANIES), "gold_passages.json": encode(gold),
             "tasks.json": encode(labels)}
    files.update({f"{name}_ids.json": encode(ids) for name, ids in populations.items()})
    files["manifest.json"] = encode({
        "dataset": "finrate", "status": "SUPPLEMENTARY — no official test split",
        "source": "GGLabYale/Fin-RATE", "revision": REVISION, "input_sha256": SHA,
        "selection": "All filings for refiners VLO PSX and apparel RL VFC FIGS, then all questions with every evidence ID present.",
        "seed": SEED, "dev_rule": "First 5% per task rounded half up by ascending SHA256(seed:question_id).",
        "test_rule": "Local DR-QA subset of retrieval. Retrieval excludes dev.",
        "groups": len(groups), "sections": len(corpus), "questions": len(labels),
        "uncited_sections": len(set(corpus) - {p for refs in gold.values() for p in refs}),
        "tasks": Counter(labels.values()),
        "splits": {k: Counter(labels[q] for q in ids) for k, ids in populations.items()},
        "sections_by_company": Counter(p["company"] for p in corpus.values()),
        "sections_by_form": Counter(p["filing_type"] for p in corpus.values()),
        "sections_by_filing_year": Counter(p["filing_date"][:4] for p in corpus.values()),
        "corpus_sha256": digest(outputs["corpus.jsonl"]), "questions_sha256": digest(outputs["questions.jsonl"]),
        "frozen_sha256": {k: digest(v) for k, v in files.items()},
    })
    return outputs, files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "check", "questions"])
    args = parser.parse_args()
    outputs, files = build(DATA / "raw")
    for directory, artifacts in [(FROZEN, files), (DATA, outputs)]:
        for name, payload in artifacts.items():
            path = directory / name
            if args.action == "freeze" or (args.action == "questions" and name == "questions.jsonl"):
                directory.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            elif path.read_bytes() != payload:
                raise SystemExit(f"SUPPLEMENTARY Fin-RATE mismatch: {name}")
    print("SUPPLEMENTARY Fin-RATE", args.action, "187 groups, 1863 sections,", COUNTS)


if __name__ == "__main__":
    main()
