"""make eval and make eval-fresh: recompute the scores of saved runs.

Usage: uv run python -m evaluation.finmultihopqa.evaluate [--split S] [--arms A ...] [--judge-model M]
       uv run python -m evaluation.finmultihopqa.evaluate --fresh --real-api --max-usd N ...

A saved run is results/<dataset>/<arm>/ with answers.jsonl and the manifest the generation runner
wrote. Each saved run names its own retrieve function, model, budget and prompt, so this command needs
no configuration: it reruns what the manifests say was run.

Default (make eval): REPLAY. No API call is possible. Every arm is rerun from the saved retrievals and
the saved model replies into a scratch directory, the result is compared byte for byte with the saved
answers, the judge is replayed from its saved verdicts if --judge-model is given, and the scorer runs
on the replayed answers. Nothing saved is modified.

--fresh (make eval-fresh): REGENERATE. Every response is made again, with an empty cache of its own,
into a new directory. Saved runs and their caches are left alone. If any arm or the judge uses a real
model this spends money: it is refused without both --real-api and --max-usd, and the cap covers the
whole run.

Writes, under results/<dataset>/eval/<split>/ or results/<dataset>/eval-fresh/<split>/<time>/:
    manifest.json   the evaluation manifest: engine commit, prompts in full with checksums, model ids,
                    input checksums, frozen id files, evaluation settings, and per arm what was saved,
                    what was reproduced, what it cost when it was first made and how long the replay took
    scores.json     the scorer's full output        report.txt   the same, as text
    rows.jsonl      per-question values (no gold ids)

Cost and time are reported in two places that are never added together:
    measured   what the responses cost and how long they took when they were first made
    replay     how long this command took to read them back, which says nothing about the system

Evaluator code: it reads the gold passages through the scorer. Nothing that retrieves or answers may import it.
"""
import argparse, json, runpy, shutil, statistics, sys, time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from engine import manifest as M
from engine.generation import run as G
from engine.generation.context import prompt_checksum, prompt_parts
from engine.generation.generate import STAND_IN_MODEL

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score  # noqa: E402

DATASET = score.DATASET
REPORTED_SPLITS = ("retrieval", "test")   # what `make eval` covers when no split is named; dev only on request
JUDGE_SEED = 20261213


class Refused(Exception):
    """The evaluation cannot start as asked. Nothing is written."""


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().split("\n") if line.strip()]


def saved_runs(root, split, arms=None):
    """{arm: its run manifest} for the saved generation runs of one split, in name order."""
    found = {}
    for path in sorted((Path(root) / "results" / DATASET).glob("*/manifest.json")):
        manifest = json.loads(path.read_text())
        if manifest.get("kind", "generation") == "generation" and manifest.get("split") == split and manifest.get("arm") == path.parent.name:
            found[path.parent.name] = manifest
    if arms:
        missing = [a for a in arms if a not in found]
        if missing:
            raise Refused(f"no saved {split} run for: {', '.join(missing)}. Saved: {', '.join(found) or 'none'}")
        found = {a: found[a] for a in arms}
    return found


def replay_only(saved, arm):
    """A retrieve function that stands for the saved one and refuses to retrieve: a replay reads saved
    retrievals, and a question without one is reported, not looked up again."""
    def retrieve(question, dataset, top_k, token_budget):
        raise LookupError("no saved retrieval for this question")
    module, _, name = saved["retrieve"].partition(":")
    retrieve.__module__, retrieve.__name__ = module, name or "retrieve"
    if saved.get("stand_in"):
        retrieve.stand_in = True
        if "[" in saved["retrieve"]:     # bound by an offline_*_retrievers() call: the runner wants a callable that names its arm
            retrieve.arm, retrieve.dataset, retrieve.spec = arm, saved["dataset"], saved["retrieve"]
    return retrieve


def measured(records):
    """What the saved answers cost and how long they took when they were first made."""
    latency = sorted(r["latency_ms"] for r in records)
    return {"answers": len(records), "cost_usd": round(sum(r["cost_usd"] for r in records), 6),
            "input_tokens": sum(r["input_tokens"] for r in records), "output_tokens": sum(r["output_tokens"] for r in records),
            "latency_ms_total": sum(latency), "latency_ms_median": statistics.median(latency) if latency else None}


def judge_step(split, arms, results_dir, frozen_dir, model, private, live=False, cap=Decimal(0), source=None, seed=JUDGE_SEED):
    """Run the judge (evaluation/finmultihopqa/judge.py) on these arms and return its labels directory.
    Without `live` it can only read saved verdicts; a missing one raises ValueError."""
    judge = runpy.run_path(str(HERE / "judge.py"))
    provider = judge["StandIn"]() if model == "offline" else judge["OpenAI"](model)
    args = SimpleNamespace(arms=list(arms), split=split, frozen_dir=Path(frozen_dir), results_dir=Path(results_dir), seed=seed,
                           live=live, cap_usd=cap)
    extra = {"source": Path(source)} if source else {}
    return judge["run"](args, provider, root=Path(private), **extra)


def judge_measured(labels_dir, arms, split):
    """What the verdicts behind these labels cost and took when they were first made, each verdict once."""
    entries = {}
    for arm in arms:
        for verdict in json.loads((Path(labels_dir) / arm / f"{split}.json").read_text())["labels"].values():
            key = verdict.get("key")
            path = Path(labels_dir) / "cache" / f"{key}.json"
            if key and key not in entries and path.is_file():
                entries[key] = json.loads(path.read_text())
    return {"verdicts": len(entries), "cost_usd": float(sum(Decimal(e["cost_usd"]) for e in entries.values())),
            "input_tokens": sum(e["input_tokens"] for e in entries.values()), "output_tokens": sum(e["output_tokens"] for e in entries.values()),
            "latency_ms_total": round(sum(e["latency_ms"] for e in entries.values()), 3)}


def ingest_manifests(root):
    """The ingest manifests on disk, summarised. Which graph an arm read is not recorded per answer."""
    found = []
    for path in sorted((Path(root) / "results" / DATASET / "ingest").glob("*/manifest.json")):
        manifest = json.loads(path.read_text())
        found.append({"manifest": M.file_record(path, root), **{k: manifest.get(k) for k in ("mode", "stand_in", "model", "store", "measured")}})
    return found


def evaluate(split, *, root=G.ROOT, arms=None, fresh=False, real_api=False, max_usd=None, judge_model=None, out=None,
             judge_source=None, judge_private=None, k=10, bootstrap_reps=score.BOOTSTRAP_REPS, seed=score.BOOTSTRAP_SEED, log=print):
    """Evaluate the saved runs of one split. Returns the evaluation manifest. Raises Refused before writing."""
    root = Path(root)
    if split not in score.SPLITS:
        raise Refused(f"--split must be one of {', '.join(score.SPLITS)}")
    runs = saved_runs(root, split, arms)
    if not runs:
        raise Refused(f"no saved {split} runs under results/{DATASET}/. Make one with `make answers SPLIT={split} ARM=...`")
    spends = [a for a, m in runs.items() if m["model"] != STAND_IN_MODEL] + (["the judge"] if judge_model not in (None, "offline") else [])
    if fresh and spends:
        expected = sum(m.get("usage", {}).get("cost_usd", 0.0) for m in runs.values() if m["model"] != STAND_IN_MODEL)
        if not real_api or not (max_usd and max_usd > 0):
            raise Refused(f"a fresh evaluation calls real models for {', '.join(spends)} and spends money: it needs REAL_API=1 and "
                          f"MAX_USD. The saved answers cost ${expected:.2f} at list price when first made; the judge is extra.")
    elif real_api or max_usd:
        raise Refused("REAL_API and MAX_USD only apply to a fresh evaluation of runs that use a real model")

    frozen_dir = root / "datasets" / DATASET / "frozen"
    stamp = M.now()
    base = root / "results" / DATASET / ("eval-fresh" if fresh else "eval") / split
    out = Path(out) if out else (base / stamp.replace(":", "").replace("+0000", "Z") if fresh else base)
    work, cache = out / ("run" if fresh else "replay"), (out / "cache" if fresh else None)
    if work.exists():
        shutil.rmtree(work)   # this command's own scratch from an earlier evaluation of the same split
    out.mkdir(parents=True, exist_ok=True)
    results_dir = work / "results" / DATASET
    remaining = float(max_usd) if fresh and spends else None
    paid, generation_seconds, arm_blocks, stopped = 0.0, 0.0, {}, None

    for arm, saved in runs.items():
        saved_dir = root / "results" / DATASET / arm
        saved_records = read_jsonl(saved_dir / "answers.jsonl") if (saved_dir / "answers.jsonl").is_file() else []
        settings = {k_: saved[k_] for k_ in ("model", "effort", "max_tokens", "context_budget", "top_k")}
        real = saved["model"] != STAND_IN_MODEL
        started = time.perf_counter()
        try:
            produced = G.run(split=split, arm=arm, dataset=DATASET, root=root, out_root=work, cache_root=cache, log=lambda *_: None,
                             retrieve=saved["retrieve"] if fresh else replay_only(saved, arm), **settings,
                             allow_api_calls=bool(fresh and real), max_usd=remaining if fresh and real else None)
        except G.Refused as error:
            raise Refused(f"{arm}: {error}")
        seconds = time.perf_counter() - started
        generation_seconds += seconds
        this = produced["this_run"]
        paid += this["paid_usd"]
        if remaining is not None:
            remaining = max(0.0, float(max_usd) - paid)
        produced_path = results_dir / arm / "answers.jsonl"
        same = produced_path.is_file() and (saved_dir / "answers.jsonl").is_file() and produced_path.read_bytes() == (saved_dir / "answers.jsonl").read_bytes()
        arm_blocks[arm] = {
            "stand_in": bool(saved.get("stand_in")), "retrieve": saved["retrieve"], **settings, "prompt_sha256": saved.get("prompt_sha256"),
            "saved": {"manifest": M.file_record(saved_dir / "manifest.json", root), "answers": M.file_record(saved_dir / "answers.jsonl", root),
                      "engine_commits": saved.get("engine_commits"), "measured": measured(saved_records)},
            "produced": {"answers": M.file_record(produced_path, root), "counts": produced["counts"], "complete": produced["complete"],
                         **({"measured": measured(read_jsonl(produced_path))} if fresh and produced_path.is_file() else {})},
            **({} if fresh else {"matches_saved_answers": same, "prompt_unchanged": saved.get("prompt_sha256") == prompt_checksum()}),
            ("run" if fresh else "replay"): {"seconds": round(seconds, 3), "model_calls": this["model_calls"],
                                              "replies_from_disk": this["replies_from_disk"], "not_cached": this["not_cached"],
                                              "paid_usd": this["paid_usd"]}}
        if produced.get("stopped"):
            stopped = f"{arm}: {produced['stopped']}"
            break

    scored = [a for a in arm_blocks if (results_dir / a / "answers.jsonl").is_file()]
    judge = {"model": judge_model, "status": "not asked for: answers are scored on retrieval, citations and cost only"}
    labels_dir, judge_seconds = None, 0.0
    if judge_model and scored and not stopped:
        private = Path(judge_private) if judge_private else (out / "judge" if fresh else HERE / ".judge")
        started = time.perf_counter()
        try:
            live = bool(fresh and judge_model != "offline")
            labels_dir = judge_step(split, scored, results_dir, frozen_dir, judge_model, private, live=live,
                                    cap=Decimal(str(remaining)) if live else Decimal(0), source=judge_source)
            spent = judge_measured(labels_dir, scored, split)
            judge = {"model": judge_model, "status": "regenerated" if fresh else "replayed from saved verdicts",
                     ("measured" if not fresh else "this_run"): spent}
            if live:
                paid += spent["cost_usd"]
        except (ValueError, RuntimeError, OSError, score.ScoreError) as error:
            judge = {"model": judge_model, "status": f"failed: {error}"}
        judge_seconds = time.perf_counter() - started

    started = time.perf_counter()
    result, rows = score.score(split, scored, results_dir, frozen_dir, k, labels_dir=labels_dir, bootstrap_reps=bootstrap_reps, seed=seed) \
        if scored else ({}, {})
    scoring_seconds = time.perf_counter() - started
    outputs = {}
    if scored:
        (out / "scores.json").write_text(json.dumps(result, indent=1) + "\n")
        (out / "report.txt").write_text(score.render(result) + "\n")
        (out / "rows.jsonl").write_text("".join(json.dumps({"question_id": q, "arm": arm, "split": split, **row}) + "\n"
                                                for arm in scored for q, row in rows[arm].items()))
        outputs = {name: M.file_record(out / name, root) for name in ("scores.json", "report.txt", "rows.jsonl")}
        if "judge" in result:
            judge["prompt_sha256"], judge["seed"] = result["judge"]["prompt_sha256"], result["judge"]["seed"]

    blocks = list(arm_blocks.values())
    reproduced = None if fresh else all(b["matches_saved_answers"] and b["produced"]["complete"] for b in blocks)
    ok = not stopped and not judge["status"].startswith("failed") and (all(b["produced"]["complete"] for b in blocks) if fresh else reproduced)
    manifest = {
        "kind": "evaluation", "mode": "fresh" if fresh else "replay", "dataset": DATASET, "split": split,
        "population": score.SPLITS[split][1], "created_at": stamp, "complete": bool(ok), "stopped": stopped,
        "stand_in": any(b["stand_in"] for b in blocks) or judge_model == "offline",
        "engine": M.engine_state(), "environment": M.environment(),
        "frozen": {**M.frozen_files(root, DATASET), "gold_passages.json": M.file_record(frozen_dir / "gold_passages.json", root)},
        "inputs": {"corpus": M.file_record(root / "data" / DATASET / "corpus.jsonl", root),
                   "questions": M.file_record(root / "data" / DATASET / "questions.jsonl", root),
                   "twins": M.file_record(score.TWINS, root), "ingest": ingest_manifests(root)},
        "prompts": {"answer": M.prompt_record(prompt_parts(), prompt_checksum()),
                    "judge": {"sha256": judge.get("prompt_sha256"), "text": "in evaluation/finmultihopqa/judge.py (PROMPT)"} if labels_dir else None},
        "models": {"answer": {arm: b["model"] for arm, b in arm_blocks.items()}, "judge": judge_model if labels_dir else None},
        "settings": {"arms": list(arm_blocks), "k": k, "bootstrap": {"reps": bootstrap_reps, "seed": seed}, "judge_seed": JUDGE_SEED,
                     "context": {arm: {"context_budget": b["context_budget"], "top_k": b["top_k"]} for arm, b in arm_blocks.items()},
                     "twin_pairs": result.get("twins", {}).get("pairs") if scored else None},
        "arms": arm_blocks, "judge": judge, "outputs": outputs,
        "measured": {"what": "cost and time of the saved responses when they were first made" if not fresh
                     else "cost and time of the responses this run made",
                     "answers_cost_usd": round(sum(b["saved" if not fresh else "produced"].get("measured", {}).get("cost_usd", 0.0) for b in blocks), 6),
                     "judge_cost_usd": (judge.get("measured") or judge.get("this_run") or {}).get("cost_usd"),
                     "by_arm": {arm: b["saved" if not fresh else "produced"].get("measured") for arm, b in arm_blocks.items()}},
        ("this_run" if fresh else "replay"): {
            "what": "wall-clock time of this command" + ("" if fresh else ": reading saved responses back, not a measurement of the system"),
            "generation_seconds": round(generation_seconds, 3), "judge_seconds": round(judge_seconds, 3),
            "scoring_seconds": round(scoring_seconds, 3), "model_calls": sum(b["run" if fresh else "replay"]["model_calls"] for b in blocks),
            "paid_usd": round(paid, 6), "max_usd": float(max_usd) if remaining is not None else None}}
    if not fresh:
        manifest["reproduced_saved_answers"] = reproduced
    M.write(out / "manifest.json", manifest)

    rel = M.portable(out, root)
    log(f"{DATASET} {split} ({score.SPLITS[split][1]}): {len(arm_blocks)} arm(s), {'regenerated' if fresh else 'replayed from saved responses'}"
        + (" [stand-in: not a result]" if manifest["stand_in"] else ""))
    for arm, b in arm_blocks.items():
        how = b["run" if fresh else "replay"]
        state = "" if fresh else (" reproduced the saved answers byte for byte" if b["matches_saved_answers"] else " DOES NOT MATCH the saved answers")
        log(f"  {arm}: {b['produced']['counts']['answered']} of {b['produced']['counts']['questions']} answered;{state} "
            f"({how['model_calls']} model calls, {how['replies_from_disk']} replies from disk, {how['not_cached']} not saved)")
    m, r = manifest["measured"], manifest["this_run" if fresh else "replay"]
    log(f"  measured ({m['what']}): answers ${m['answers_cost_usd']:.6f}"
        + (f", judge ${m['judge_cost_usd']:.6f}" if m["judge_cost_usd"] is not None else ", judge not run"))
    log(f"  {'this run' if fresh else 'replay time, not a measurement'}: generation {r['generation_seconds']:.1f} s, judge {r['judge_seconds']:.1f} s, "
        f"scoring {r['scoring_seconds']:.1f} s; {r['model_calls']} model calls, ${r['paid_usd']:.4f} paid")
    log(f"  judge: {judge['status']}")
    log(f"  written to {rel}/ (manifest.json, scores.json, report.txt, rows.jsonl)")
    if stopped:
        log(f"  STOPPED: {stopped}")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Recompute the scores of saved runs: replay by default, regenerate with --fresh.")
    ap.add_argument("--split", choices=list(score.SPLITS), help="default: every reported split that has saved runs (retrieval, test)")
    ap.add_argument("--arms", nargs="+", metavar="ARM", help="default: every saved run of the split")
    ap.add_argument("--judge-model", help="judge the answers too: 'offline' (a stand-in) or a model id of judge.py")
    ap.add_argument("--fresh", action="store_true", help="make every response again instead of replaying saved ones")
    ap.add_argument("--real-api", action="store_true", help="with --fresh: permit paid calls. Needs --max-usd")
    ap.add_argument("--max-usd", type=float, help="with --fresh --real-api: hard cap on what the whole evaluation may spend")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--bootstrap-reps", type=int, default=score.BOOTSTRAP_REPS)
    ap.add_argument("--root", type=Path, default=G.ROOT, help="directory holding datasets/, data/ and results/")
    ap.add_argument("--out", type=Path, help="where to write; default results/<dataset>/eval[-fresh]/<split>/")
    args = ap.parse_args(argv)
    splits = [args.split] if args.split else [s for s in REPORTED_SPLITS if saved_runs(args.root, s)]
    if not splits:
        print(f"refused: no saved retrieval or test runs under results/{DATASET}/. Make one with `make answers`, or name --split dev "
              f"to evaluate tuning runs.", file=sys.stderr)
        return 2
    worst = 0
    for split in splits:
        try:
            manifest = evaluate(split, root=args.root, arms=args.arms, fresh=args.fresh, real_api=args.real_api, max_usd=args.max_usd,
                                judge_model=args.judge_model, out=args.out, k=args.k, bootstrap_reps=args.bootstrap_reps)
        except Refused as error:
            print(f"refused: {error}", file=sys.stderr)
            return 2
        worst = max(worst, 3 if manifest["stopped"] else 0 if manifest["complete"] else 1)
    return worst


if __name__ == "__main__":
    sys.exit(main())
