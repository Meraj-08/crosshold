"""Supplementary Fin-RATE cross-family check. Cache only unless explicitly enabled."""
import argparse
import fcntl
import json
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.finrate import paper_pipeline as paper
from evaluation.finmultihopqa import score, codex_judge

MODEL = "gpt-5.6-luna"
SEED = 20261213
CACHE = paper.CACHE / "rejudge" / MODEL / paper.JUDGE_PROMPT_SHA256
OUTPUT = paper.finrate.RESULTS / "paper_comparison_retrieval_codex.json"
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["response"],
          "properties": {"response": {"type": "string"}}}


def answer_path(root, arm):
    if arm in paper.PIPELINES:
        return root / "paper_baselines/retrieval/answers" / f"{arm}.jsonl"
    return root / paper.WINDOW / "retrieval" / arm / "answers.jsonl"


def load(root, arm, wanted):
    path = answer_path(root, arm)
    rows = {}
    with path.open(encoding="utf-8") as stream:
        for i, row in enumerate(map(json.loads, stream), 1):
            q = row.get("question_id")
            if (not isinstance(q, str) or q in rows or row.get("arm", arm) != arm
                    or not isinstance(row.get("answer"), str)
                    or row.get("model", paper.ANSWER_MODEL) != paper.ANSWER_MODEL):
                raise ValueError(f"{path}:{i}: invalid answer, duplicate ID or wrong arm/model")
            rows[q] = row["answer"].strip()
    if not wanted <= rows.keys():
        raise ValueError(f"{path}: missing {len(wanted - rows.keys())} required IDs")
    return rows


def validate(raw, count):
    """Reject inconsistent paper verdicts without importing FinMultiHopQA's 0–10 rubric."""
    try:
        text = json.loads(raw)["response"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(text, str):
        return None
    labels = re.findall(r"(?im)^\s*VERDICT:\s*(\w+)\s*$", text)
    if len(labels) != 1 or labels[0].upper() != paper.verdict(text):
        return None
    label = labels[0].upper()
    if label not in ("CORRECT", "PARTIAL", "INCORRECT", "FAILURE"):
        return None
    summary = re.search(r"(?i)KEY POINTS SUMMARY:\s*matched=(\d+);\s*partial=(\d+);\s*missing=(\d+);\s*incorrect=(\d+)", text)
    group = re.search(r"(?im)^PRIMARY_GROUP:\s*(\w+)\s*$", text)
    if not summary or not group or sum(map(int, summary.groups())) != count:
        return None
    if group[1].upper() not in ("NONE", "GENERATION_RELATED", "FINANCE_NUMERIC_SEMANTIC", "QUERY_CONTEXT"):
        return None
    if (label == "CORRECT") != (group[1].upper() == "NONE"):
        return None
    if label == "CORRECT" and int(summary[1]) != count:
        return None
    if label == "PARTIAL" and (int(summary[4]) or (count and int(summary[1]) == count)):
        return None
    return label


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def grade(jobs, cache, provider, live):
    def one(key):
        prompt, count = jobs[key]
        path = cache / f"{key}.{attempt}.json"
        if not path.exists():
            if not live:
                raise ValueError("Cache miss. Live requests require --live")
            raw, inputs, outputs, _ = provider.prompt_once(prompt, paper.JUDGE_SYSTEM, SCHEMA)
            save(path, dict(reply=raw, input_tokens=inputs, output_tokens=outputs))
        return key, validate(json.loads(path.read_text())["reply"], count)

    # Finish the current batch on a transport error, without starting another batch.
    keys = sorted(jobs)
    results = {}
    with ThreadPoolExecutor(max_workers=provider.workers) as pool:
        for i in range(0, len(keys), provider.workers):
            pending = keys[i:i + provider.workers]
            for attempt in (1, 2):
                if not pending:
                    break
                for key, label in pool.map(one, pending):
                    results[key] = label
                pending = [key for key in pending if not results[key]]
            if pending:
                raise ValueError(f"Two inconsistent replies for {pending[0]}. Inspect private cache.")
    return results


def run(root, cache, workers=1, live=False):
    if live and os.environ.get("CROSSHOLD_JUDGE_TRANSPORT") != "codex":
        raise ValueError("Set CROSSHOLD_JUDGE_TRANSPORT=codex to enable live judging")
    provider = codex_judge.Codex(MODEL, workers)
    ids, tasks, _ = paper.finrate.population("retrieval")
    parent = paper.sample(ids, paper.SAMPLE["paper_rag_bm25"])
    selected = random.Random(SEED).sample(parent, 100)
    sample = {"rule": "random.Random(seed).sample in PR #19 BM25+R hash order",
              "seed": SEED, "parent_questions": len(parent), "questions": len(selected), "ids": selected}
    records = {arm: load(root, arm, set(parent if arm == "paper_rag_bm25" else selected))
               for arm in paper.JUDGED}
    items = paper.paper_items(set(selected))
    jobs, keys = {}, {}
    for arm, rows in records.items():
        for q in selected:
            question, gold, points = items[q]
            if rows[q]:
                prompt = paper.judge_prompt(question, gold, rows[q], points)
                key = paper.digest([MODEL, provider.transport, paper.JUDGE_SYSTEM, SCHEMA, prompt])
                jobs[key] = prompt, len(points)
                keys[arm, q] = key

    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (cache / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        save(cache / "sample.json", sample)
        grades = grade(jobs, cache, provider, live)
    verdicts = {arm: {q: grades[keys[arm, q]] if (arm, q) in keys else "FAILURE"
                      for q in selected} for arm in paper.JUDGED}
    groups = {"all": selected, **{t: [q for q in selected if tasks[q] == t]
                                 for t in sorted({tasks[q] for q in selected})}}
    table = paper.accuracy_table(paper.JUDGED, groups, "sample", selected, verdicts, versus="hybrid")
    return {"dataset": "finrate", "status": "SUPPLEMENTARY — no official test split", "split": "retrieval",
            "paper": "Jiang et al., Fin-RATE, KDD '26, arXiv 2602.07294", "answer_model": paper.ANSWER_MODEL,
            "paper_pipelines": {a: {"retriever": r, "top_k_chunks": paper.PAPER_TOP_K, "prompt": "Appendix O.1"}
                                for a, r in paper.PIPELINES.items()},
            "judge": {"model": MODEL, "transport": provider.transport, "billing": provider.billing,
                      "prompt_source": paper.SOURCE, "prompt_sha256": paper.JUDGE_PROMPT_SHA256,
                      "note": "Single cross-family judge, outside the paper ensemble"},
            "sample": sample, "accuracy": {"sample": table},
            "bootstrap": {"reps": score.BOOTSTRAP_REPS, "seed": score.BOOTSTRAP_SEED}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory mirroring results/finrate")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    report = run(args.root, CACHE, args.workers, args.live)
    save(OUTPUT, report)
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
