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


SUMMARY = re.compile(r"(?i)KEY POINTS SUMMARY:\s*matched=(\d+);\s*partial=(\d+);\s*missing=(\d+);\s*incorrect=(\d+)")


def untagged_failure(raw, count):
    """Accuracy-only exception. Both attempts must independently satisfy this rule."""
    if count < 1 or validate(raw, count) != ("FAILURE", False):
        return False
    text = json.loads(raw)["response"]
    groups = re.findall(r"(?im)^PRIMARY_GROUP:([^\n]*)$", text)
    return ([g.strip().upper() for g in groups] == ["NONE"]
            and SUMMARY.findall(text) == [("0", "0", str(count), "0")])


def validate(raw, count):
    """Return (label, tagged). Retry inconsistent summaries, stop on invalid labels."""
    try:
        text = json.loads(raw)["response"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("Invalid verdict label: unreadable reply") from None
    labels = re.findall(r"(?im)^[ \t]*VERDICT:([^\n]*)$", text) if isinstance(text, str) else []
    label = labels[0].strip().upper() if len(labels) == 1 else None
    if label not in ("CORRECT", "PARTIAL", "INCORRECT", "FAILURE") or label != paper.verdict(text):
        raise ValueError("Invalid verdict label. Inspect private cache.")
    summary = SUMMARY.search(text)
    if not summary or sum(map(int, summary.groups())) != count:
        return None, False
    if label == "CORRECT" and int(summary[1]) != count:
        return None, False
    if label == "PARTIAL" and (int(summary[4]) or (count and int(summary[1]) == count)):
        return None, False

    groups = re.findall(r"(?im)^PRIMARY_GROUP:[ \t]*(\S+)[ \t]*$", text.upper())
    subtypes = re.findall(r"(?im)^PRIMARY_SUBTYPE:[ \t]*(\S+)[ \t]*$", text.upper())
    if label == "CORRECT":
        return label, groups == subtypes == ["NONE"]
    allowed = {"GENERATION_RELATED": {"B1", "B2", "B3", "B4"},
               "FINANCE_NUMERIC_SEMANTIC": {"C1", "C2", "C3", "C4"},
               "QUERY_CONTEXT": {"D1", "D2"}}
    return label, len(groups) == len(subtypes) == 1 and subtypes[0] in allowed.get(groups[0], set())


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def grade(jobs, cache, provider, live, owners):
    def one(key):
        prompt, count = jobs[key]
        path = cache / f"{key}.{attempt}.json"
        if not path.exists():
            if not live:
                raise ValueError("Cache miss. Live requests require --live")
            raw, inputs, outputs, _ = provider.prompt_once(prompt, paper.JUDGE_SYSTEM, SCHEMA)
            save(path, dict(reply=raw, input_tokens=inputs, output_tokens=outputs))
        raw = json.loads(path.read_text())["reply"]
        try:
            label, tagged = validate(raw, count)
        except ValueError as exc:
            raise ValueError(f"{exc} Item {key}, attempt {attempt}") from None
        return key, label, tagged

    # Finish the current batch on a transport error, without starting another batch.
    keys = sorted(jobs)
    results, untagged = {}, []
    report = cache / "untagged.json"
    save(report, untagged)
    with ThreadPoolExecutor(max_workers=provider.workers) as pool:
        for i in range(0, len(keys), provider.workers):
            pending = keys[i:i + provider.workers]
            for attempt in (1, 2):
                if not pending:
                    break
                retry = []
                for key, label, tagged in pool.map(one, pending):
                    if not tagged and attempt == 1:
                        retry.append(key)
                        continue
                    if not label:
                        raise ValueError(f"Two inconsistent replies for {key}. Inspect private cache.")
                    if not tagged:
                        replies = [json.loads((cache / f"{key}.{i}.json").read_text())["reply"] for i in (1, 2)]
                        if not all(untagged_failure(raw, jobs[key][1]) for raw in replies):
                            raise ValueError(f"Unresolved error tagging for {key}. Inspect private cache.")
                        for arm, q in owners[key]:
                            untagged.append(dict(question_id=q, arm=arm, tag="UNTAGGED", label=label,
                                                 raw_replies=replies))
                        save(report, untagged)
                        if len(untagged) > 5:
                            raise ValueError("More than five UNTAGGED items. Inspect private untagged.json.")
                    results[key] = label
                pending = retry
    counts = {arm: sum(item["arm"] == arm for item in untagged) for arm in paper.JUDGED}
    return results, counts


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
    jobs, keys, owners = {}, {}, {}
    for arm, rows in records.items():
        for q in selected:
            question, gold, points = items[q]
            if rows[q]:
                prompt = paper.judge_prompt(question, gold, rows[q], points)
                key = paper.digest([MODEL, provider.transport, paper.JUDGE_SYSTEM, SCHEMA, prompt])
                jobs[key] = prompt, len(points)
                keys[arm, q] = key
                owners.setdefault(key, []).append((arm, q))

    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (cache / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        save(cache / "sample.json", sample)
        grades, counts = grade(jobs, cache, provider, live, owners)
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
            "sample": sample, "untagged_by_arm": counts, "accuracy": {"sample": table},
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
