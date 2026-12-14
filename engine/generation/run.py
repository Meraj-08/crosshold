"""Answer the questions of one split with one arm, and write results/<dataset>/<arm>/answers.jsonl.

Usage: uv run python -m engine.generation.run --split dev --arm standin
       uv run python -m engine.generation.run --split dev --arm hybrid --retrieve engine.hybrid.arms:hybrid \\
           --model claude-opus-5-5 --allow-api-calls --max-usd 5

Without --allow-api-calls no API call can happen: the default model is a stand-in, and a real model
is replayed from saved replies only. With it, --max-usd is required and is a hard cap.

--transport claude-code (or CROSSHOLD_ANSWER_TRANSPORT=claude-code) asks the same model the same request through
headless Claude Code on the signed-in subscription instead of the API: engine/extraction/claude_code.py. It still needs
--allow-api-calls (alias --allow-model-calls) and --max-usd, which then caps list-price-equivalent tokens, not charges.
Without the flag it replays saved claude-code replies only. Every real arm of a split must use one model and one
transport: the runner refuses a run that would differ from another arm's saved run, or from this arm's own answers.

Reads   datasets/<dataset>/frozen/<split>_ids.json   the question ids of the split
        data/<dataset>/questions.jsonl               question text (make questions)
        data/<dataset>/corpus.jsonl                  passage text and headers
Writes  results/<dataset>/<arm>/answers.jsonl        one answer record per line, in split order
        results/<dataset>/<arm>/manifest.json        the run manifest (engine/manifest.py): engine commit, the prompt
                                                     in full with its checksum, model id, input checksums, frozen id
                                                     files, settings, counts and cost
        results/<dataset>/<arm>/failures.jsonl       questions the model declined or could not finish. Those marked
                                                     "transient" (throttled, timed out) are asked again by the next run;
                                                     the others only with --retry-failed
Caches  .cache/generation/<dataset>/                 model replies (engine/extraction/llm.py)
        .cache/retrieval/<dataset>/<arm>/            retrieval results, so a rerun needs no retriever

It never opens the gold passages or the reference answers. A run that stops, for any reason, is
continued by the same command: answered questions are not asked again.
"""
import argparse, asyncio, hashlib, importlib, json, math, os, re, sys
from pathlib import Path

from .. import manifest as M
from .context import CONTEXT_RULE, prompt_checksum, prompt_parts
from .generate import (DEFAULT_CONTEXT_BUDGET, DEFAULT_EFFORT, DEFAULT_MAX_TOKENS, STAND_IN_ARM, STAND_IN_MODEL, STAND_IN_TRANSPORT,
                       TRANSPORTS, Budget, BudgetExceeded, Generator, NotCached, answer_transport, api_client, claude_code_client,
                       replay_client, stand_in_client)

ROOT = Path(__file__).resolve().parent.parent.parent
SPLITS = {"dev": "dev_ids.json", "retrieval": "retrieval_ids.json", "test": "test_ids.json"}
STAND_IN_RETRIEVE = "engine.generation.standin:retrieve"
SAME_ON_RESUME = ["dataset", "split", "arm", "retrieve", "model", "transport", "effort", "max_tokens", "context_budget", "top_k",
                  "prompt_sha256", "inputs"]
# Measured once (2026-12-14, claude-sonnet-5-5, one dev question): claude -p reported 8,475 input tokens where the system
# prompt and user text estimate 6,325 (one per four characters), so about 2,150 more. The estimate is not a tokenizer,
# so this is approximate.
CLAUDE_CODE_OVERHEAD_TOKENS = 2150
TRANSPORT_NOTE = (f"claude -p adds its own harness and system scaffolding to every call (about {CLAUDE_CODE_OVERHEAD_TOKENS:,} input "
                  "tokens per call more than the prompt's estimate, measured once), so input_tokens and cost_usd are not comparable with runs through the API. "
                  "cost_usd and paid_usd are list-price equivalents of the tokens, not charges: the signed-in subscription is "
                  "used, not an API key. claude -p does not enforce max_tokens, so no call has a hard output bound.")


class Refused(Exception):
    """The run cannot start as asked. Nothing is written."""


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def lines(text):
    """The non-blank lines of a JSON Lines text. Split on the newline only: str.splitlines() also breaks on
    U+2028, U+2029, U+0085 and form feed, which may sit unescaped inside a passage or a question."""
    return [line for line in text.split("\n") if line.strip()]


def read_jsonl(path):
    return [json.loads(line) for line in lines(Path(path).read_text())]


def load_retrieve(spec):
    """'package.module:function' -> the function, with the contract's signature."""
    try:
        module, name = spec.split(":")
        return getattr(importlib.import_module(module), name)
    except (ValueError, ImportError, AttributeError) as e:
        raise Refused(f"--retrieve {spec!r} is not an importable module:function ({e})")


def recorded_transport(manifest):
    """The transport a saved run used. Manifests written before transports were recorded used the API."""
    return manifest.get("transport") or (STAND_IN_TRANSPORT if manifest.get("model") == STAND_IN_MODEL else "api")


def other_arms(results, dataset, split, arm, model, transport):
    """Refuse when another real arm's saved run of this split used another answer model or transport."""
    for path in sorted(Path(results).glob("*/manifest.json")):
        try:
            other = json.loads(path.read_text())
        except ValueError:
            continue
        if (path.parent.name == arm or other.get("kind", "generation") != "generation" or other.get("split") != split
                or other.get("dataset", dataset) != dataset or other.get("stand_in") or other.get("model") == STAND_IN_MODEL):
            continue
        if (other.get("model"), recorded_transport(other)) != (model, transport):
            raise Refused(f"arm {path.parent.name!r} answered {dataset} {split} with {other.get('model')} via {recorded_transport(other)}, "
                          f"and this run would use {model} via {transport}. Every arm of a split uses one answer model and one "
                          f"transport: move that run away, or use the same settings")


def engine_commit(root=ROOT):
    """(commit of this code, engine/ has uncommitted changes), or (None, None) outside a git checkout."""
    state = M.engine_state(root)
    return state["commit"], state["dirty"]


def cached_retrieve(retrieve, cache_dir, fresh):
    """`retrieve`, with each result saved on disk the first time and read from there afterwards.
    The passage texts are not saved: the generator takes them from the corpus."""
    def call(question, dataset, top_k, token_budget):
        key = hashlib.sha256(json.dumps([question, dataset, top_k, token_budget, CONTEXT_RULE]).encode()).hexdigest()
        path = cache_dir / f"{key}.json"
        if path.exists() and not fresh:
            return json.loads(path.read_text())
        result = {k: v for k, v in retrieve(question, dataset, top_k, token_budget).items() if k != "passages"}
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result))
        return result
    return call


def run(*, split, arm, dataset="finmultihopqa", retrieve=STAND_IN_RETRIEVE, model=STAND_IN_MODEL, root=ROOT,
        context_budget=DEFAULT_CONTEXT_BUDGET, top_k=10, effort=DEFAULT_EFFORT, max_tokens=DEFAULT_MAX_TOKENS,
        allow_api_calls=False, max_usd=None, limit=None, concurrency=4, fresh=False, retry_failed=False, log=print,
        out_root=None, cache_root=None, transport=None):
    """Run or continue one arm on one split. Returns the manifest. Raises Refused before writing anything
    if the run cannot start as asked.

    out_root:   write results/<dataset>/<arm>/ under this directory instead of `root` (inputs still come from `root`).
    cache_root: keep saved replies and retrievals under this directory instead of `root`/.cache.
    Both exist so that a replay or a fresh rerun can be made beside a saved run without touching it.
    transport:  "api" or "claude-code" for a real model; None reads CROSSHOLD_ANSWER_TRANSPORT, default "api".
                The stand-in model records "stand-in" whatever is given."""
    root = Path(root)
    if split not in SPLITS:
        raise Refused(f"--split must be one of {', '.join(SPLITS)}")
    if not re.fullmatch(r"[a-z0-9_]{1,64}", arm):
        raise Refused(f"--arm {arm!r}: use lower-case letters, digits and underscores")
    if callable(retrieve):
        retrieve_fn = retrieve
        retrieve = f"{retrieve_fn.__module__}:{getattr(retrieve_fn, '__name__', type(retrieve_fn).__name__)}"
    else:
        retrieve_fn = load_retrieve(retrieve)
    version = getattr(retrieve_fn, "window_version", None)
    if version is not None:
        from engine.hybrid.finrate_windows import validate

        validate(dataset, version)
    expected = getattr(retrieve_fn, "arm", None)
    if expected and expected != arm:
        raise Refused(f"retrieve function requires arm {expected!r}")
    if getattr(retrieve_fn, "dataset", dataset) != dataset:
        raise Refused("retrieve function is bound to a different dataset")
    if expected and getattr(retrieve_fn, "stand_in", False):
        # Only the supplementary Fin-RATE window smoke check spans all splits.
        if allow_api_calls or (split != "dev" and not (version and model == STAND_IN_MODEL)):
            raise Refused("offline graph checks require dev and disabled API calls")
        retrieve = getattr(retrieve_fn, "spec", None) or f"engine.hybrid.offline:offline_retrievers[{expected}]"
    elif arm in {"standin_selfgraph_stock", "standin_hybrid", "standin_hybrid_no_walk"}:
        raise Refused("use the matching graph callable from offline_retrievers for this arm")
    elif arm in {"standin_vector", "standin_vector_filtered"}:
        raise Refused("use the matching callable from offline_vector_retrievers for this arm")

    stand_in = model == STAND_IN_MODEL or bool(getattr(retrieve_fn, "stand_in", False))
    if stand_in and arm != STAND_IN_ARM and not arm.startswith(STAND_IN_ARM + "_"):
        raise Refused(f"this run uses a stand-in ({'model' if model == STAND_IN_MODEL else 'retrieve function'}), so its "
                      f"output is not a result: name the arm {STAND_IN_ARM!r} or {STAND_IN_ARM}_something, not {arm!r}")
    if model == STAND_IN_MODEL:
        transport = STAND_IN_TRANSPORT
    else:
        try:
            transport = answer_transport(transport)
        except ValueError as e:
            raise Refused(f"--transport: {e}")
    if allow_api_calls and model != STAND_IN_MODEL and not (max_usd and math.isfinite(max_usd) and max_usd > 0):
        raise Refused("--allow-api-calls needs --max-usd, the most this run may spend")

    paths = {"ids": root / "datasets" / dataset / "frozen" / SPLITS[split],
             "questions": root / "data" / dataset / "questions.jsonl", "corpus": root / "data" / dataset / "corpus.jsonl"}
    for name, path in paths.items():
        if not path.is_file():
            raise Refused(f"missing {path.relative_to(root)}" + (": run `make questions`" if name == "questions" else ""))
    ids = json.loads(paths["ids"].read_text())
    text = {q["question_id"]: q["question"] for q in read_jsonl(paths["questions"])}
    corpus = {p["passage_id"]: p for p in read_jsonl(paths["corpus"])}
    untexted = [q for q in ids if q not in text]
    if untexted:
        raise Refused(f"{len(untexted)} {split} questions have no text in {paths['questions'].relative_to(root)}, for example {untexted[0]}")

    out = (Path(out_root) if out_root else root) / "results" / dataset
    if version:
        out = out / version / split
    out = out / arm
    shown = M.portable(out, root)
    answers_path, manifest_path, failures_path = out / "answers.jsonl", out / "manifest.json", out / "failures.jsonl"
    if not stand_in:
        other_arms(out.parent, dataset, split, arm, model, transport)
    config = {"dataset": dataset, "split": split, "arm": arm, "retrieve": retrieve, "model": model, "transport": transport, "effort": effort,
              "max_tokens": max_tokens, "context_budget": context_budget, "top_k": top_k, "prompt_sha256": prompt_checksum(),
              "inputs": {name: {"path": path.relative_to(root).as_posix(), "sha256": sha256(path)} for name, path in paths.items()}}
    if version:
        config.update(window_version=version, status="SUPPLEMENTARY")
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    if previous:
        previous["transport"] = recorded_transport(previous)
        changed = [k for k in SAME_ON_RESUME if previous.get(k) != config[k]]
        if changed:
            raise Refused(f"{shown} holds a run with a different {', '.join(changed)}. Answers made two ways "
                          f"cannot share a file: move that directory away, or run with the same settings")
    elif answers_path.exists():
        raise Refused(f"{shown}/answers.jsonl exists without a manifest, so it cannot be continued safely")

    # ---- resume: keep what is answered, drop a line torn by an interruption ----
    done = {}
    if answers_path.exists():
        raw = answers_path.read_text()
        if raw and not raw.endswith("\n"):
            raw = raw[:raw.rfind("\n") + 1]
            answers_path.write_text(raw)
        for record in map(json.loads, lines(raw)):
            if record.get("question_id") not in set(ids) or record.get("arm") != arm:
                raise Refused(f"{shown}/answers.jsonl holds a record that is not a {split} answer of {arm}")
            if (record.get("model", model), record.get("transport", transport)) != (model, transport):
                raise Refused(f"{shown}/answers.jsonl holds an answer made with {record.get('model', model)} via "
                              f"{record.get('transport', transport)}, not {model} via {transport}")
            done[record["question_id"]] = record
    # A transient failure (throttled, timed out, usage limit) is asked again by the next run without being told to.
    failed = {f["question_id"]: f for f in read_jsonl(failures_path) if not f.get("transient")} if failures_path.exists() else {}
    if retry_failed:
        failed = {}
    pending = [q for q in ids if q not in done and q not in failed][:limit]

    cache = Path(cache_root) if cache_root else root / ".cache"
    if version:
        cache = cache / version / config["inputs"]["corpus"]["sha256"]
    options = {"effort": effort, "max_tokens": max_tokens, "fresh": fresh}
    budget = None
    if model == STAND_IN_MODEL:
        client, mode = stand_in_client(cache / "generation" / dataset, **options), "stand-in"
    elif allow_api_calls:
        budget = Budget(max_usd)
        make = claude_code_client if transport == "claude-code" else api_client
        try:
            client, mode = make(model, cache / "generation" / dataset, **options), transport
        except ValueError as e:
            raise Refused(str(e))
    else:
        client, mode = replay_client(model, cache / "generation" / dataset, transport, **{**options, "fresh": False}), "replay"
    generator = Generator(client, corpus, context_budget=context_budget, budget=budget)
    retrieve_cached = cached_retrieve(retrieve_fn, cache / "retrieval" / dataset / arm, fresh)
    log(f"{dataset} {split} {arm}: {len(ids)} questions, {len(done)} answered, {len(failed)} failed earlier, {len(pending)} to do "
        f"(model {model}, transport {transport}, mode {mode}" + (f", cap ${max_usd:.2f}" if budget else "") + ")")

    out.mkdir(parents=True, exist_ok=True)
    commit, dirty = engine_commit()
    now = M.now
    manifest = {"kind": "generation", **config, "stand_in": stand_in, "context_rule": CONTEXT_RULE,
                **({"transport_note": TRANSPORT_NOTE} if transport == "claude-code" else {}),
                "prompts": {"answer": M.prompt_record(prompt_parts(), prompt_checksum())}, "models": {"answer": model},
                "frozen": M.frozen_files(root, dataset), "environment": M.environment(),
                "retrieve_settings": getattr(retrieve_fn, "settings", None),
                "engine_commits": list(dict.fromkeys([*(previous or {}).get("engine_commits", []), *([commit] if commit else [])])),
                "engine_dirty": bool(dirty) or bool((previous or {}).get("engine_dirty")),
                "started_at": (previous or {}).get("started_at") or now(), "runs": (previous or {}).get("runs", 0) + 1}
    tally = {"from_disk": 0, "asked": 0, "not_cached": 0,
             "dropped_citations": (previous or {}).get("counts", {}).get("invalid_citations_dropped", 0)}
    stopped = None

    def save_manifest():
        """Write the manifest and failures.jsonl, and leave answers.jsonl in split order (atomically), so
        that a rerun from saved replies produces the same bytes whatever order the answers arrived in."""
        records = [done[q] for q in ids if q in done]
        if records and [json.loads(line)["question_id"] for line in lines(answers_path.read_text())] != [r["question_id"] for r in records]:
            tmp = answers_path.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r) + "\n" for r in records))
            os.replace(tmp, answers_path)
        if failed:
            failures_path.write_text("".join(json.dumps(failed[q]) + "\n" for q in ids if q in failed))
        elif failures_path.exists():
            failures_path.unlink()
        manifest.update({
            "counts": {"questions": len(ids), "answered": len(done), "failed": len(failed),
                       "remaining": len(ids) - len(done) - len(failed), "invalid_citations_dropped": tally["dropped_citations"]},
            "usage": {"input_tokens": sum(r["input_tokens"] for r in records), "output_tokens": sum(r["output_tokens"] for r in records),
                      "cost_usd": round(sum(r["cost_usd"] for r in records), 6)},
            "this_run": {"mode": mode, "replies_from_disk": tally["from_disk"], "model_calls": tally["asked"],
                         "not_cached": tally["not_cached"], "paid_usd": round(budget.spent, 6) if budget else 0.0,
                         "max_usd": max_usd if budget else None},
            "complete": len(done) == len(ids), "stopped": stopped, "updated_at": now()})
        M.write(manifest_path, manifest)

    async def one(question_id):
        retrieval = retrieve_cached(text[question_id], dataset, top_k, context_budget)
        if version and retrieval.get("window_version") != version:
            raise Refused("window version mismatch")
        return await generator.answer_with_details(text[question_id], retrieval, arm, dataset=dataset, question_id=question_id)

    async def work():
        nonlocal stopped
        for start in range(0, len(pending), concurrency):
            window = pending[start:start + concurrency]
            results = await asyncio.gather(*(one(q) for q in window), return_exceptions=True)
            with answers_path.open("a") as answers:
                for question_id, result in zip(window, results):
                    if isinstance(result, BudgetExceeded):
                        stopped = f"spending cap reached: {result}"
                    elif isinstance(result, NotCached):
                        tally["not_cached"] += 1
                    elif isinstance(result, KeyboardInterrupt | asyncio.CancelledError):
                        raise result
                    elif isinstance(result, Exception):  # declined, cut off at max_tokens, or an API error
                        failed[question_id] = {"question_id": question_id, "error": f"{type(result).__name__}: {result}",
                                               **({"transient": True} if getattr(result, "transient", False) else {})}
                        if getattr(result, "kind", None) == "usage_limit":   # asking more now only fails more
                            stopped = f"claude -p usage limit: {result}"
                    else:
                        record, details = result
                        answers.write(json.dumps(record) + "\n")
                        done[question_id] = record
                        tally["from_disk" if details["from_disk"] else "asked"] += 1
                        tally["dropped_citations"] += len(details["dropped_citations"])
            save_manifest()
            if stopped:
                return

    try:
        asyncio.run(work())
    finally:
        save_manifest()
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Answer one split's questions with one arm and write answers.jsonl.")
    ap.add_argument("--split", required=True, choices=list(SPLITS), help="the population to answer; there is no default")
    ap.add_argument("--arm", required=True, help="directory name under results/<dataset>/; must start with 'standin' when a stand-in is used")
    ap.add_argument("--dataset", default="finmultihopqa")
    ap.add_argument("--retrieve", default=STAND_IN_RETRIEVE, metavar="MODULE:FUNCTION", help="retrieve(question, dataset, top_k, token_budget)")
    ap.add_argument("--model", default=STAND_IN_MODEL, help="answer model id; the default asks no model at all")
    ap.add_argument("--allow-api-calls", "--allow-model-calls", dest="allow_api_calls", action="store_true",
                    help="permit calls to --model through --transport; needs --max-usd")
    ap.add_argument("--max-usd", type=float, help="hard cap on what this run may spend (claude-code: on list-price-equivalent tokens)")
    ap.add_argument("--transport", choices=TRANSPORTS, help="how the answer model is reached: the API, or claude -p on the "
                    "subscription. Default: CROSSHOLD_ANSWER_TRANSPORT, else api")
    ap.add_argument("--context-budget", type=int, default=DEFAULT_CONTEXT_BUDGET, help="estimated tokens of passages shown to the model")
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--effort", default=DEFAULT_EFFORT)
    ap.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    ap.add_argument("--limit", type=int, help="answer at most this many more questions, then stop")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--fresh", action="store_true", help="ignore saved replies and saved retrievals")
    ap.add_argument("--retry-failed", action="store_true", help="ask again the questions listed in failures.jsonl")
    ap.add_argument("--root", type=Path, default=ROOT, help="directory holding datasets/, data/ and results/")
    args = ap.parse_args(argv)
    try:
        manifest = run(**{k: v for k, v in vars(args).items()})
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    counts, usage, this = manifest["counts"], manifest["usage"], manifest["this_run"]
    print(f"answered {counts['answered']} of {counts['questions']}; failed {counts['failed']}; remaining {counts['remaining']}")
    paid = (f"${this['paid_usd']:.4f} at list price, not charged (claude-code)" if manifest["transport"] == "claude-code"
            else f"paid ${this['paid_usd']:.4f}")
    print(f"this run: {this['model_calls']} model calls, {this['replies_from_disk']} replies read from disk, {paid}")
    if counts["answered"]:
        print(f"all answers: {usage['input_tokens']:,} tokens in, {usage['output_tokens']:,} out, ${usage['cost_usd']:.4f} at list price "
              f"(${usage['cost_usd'] / counts['answered']:.5f} per question)")
    if manifest["stopped"]:
        print(f"stopped: {manifest['stopped']}. " + ("Run the same command with a higher --max-usd to continue." if
              manifest["stopped"].startswith("spending cap") else "Run the same command later to continue."))
        return 3
    if this["not_cached"]:
        print(f"{this['not_cached']} questions have no saved reply and were skipped: no API call is made without --allow-api-calls")
        return 1
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
