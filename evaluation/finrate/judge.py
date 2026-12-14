"""SUPPLEMENTARY Fin-RATE answer judge. Evaluator-only: references never reach the application.

Reuses the FinMultiHopQA judge unchanged (prompt, ChatGPT-subscription Codex transport, verdict cache, label files),
so the two benchmarks are graded the same way. The reference is Fin-RATE's answer plus its key points, which the
benchmark uses to decide what is material. Labels go to evaluation/finrate/.judge/ (ignored) and feed
`score.py --labels`.

    CROSSHOLD_JUDGE_TRANSPORT=codex make judge DATASET=finrate SPLIT=retrieval \
      ARMS="vector_filtered vector hybrid hybrid_no_walk selfgraph_stock" \
      JUDGE_ARGS="--window-version finrate-bm25-v1 --model gpt-5.6-luna --live --cap-usd 0.01 --workers 4"

`--model claude-opus-5-5` grades through `claude -p` on a Claude subscription instead (transport claude-code), in
parallel, with list-price cost counted against --cap-usd. It is an UNOFFICIAL judge from the same family as the
answer model (self-preference risk); the label files say which model and transport judged them.
"""
import argparse
import ast
import fcntl
import hashlib
import json
import random
import runpy
import sys
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "evaluation/finmultihopqa"
sys.path[:0] = [str(SHARED), str(ROOT)]  # the shared judge imports its own `score` module by name
from datasets.finrate.adapter import SHA  # noqa: E402
from evaluation.finrate import score as finrate  # noqa: E402

shared = runpy.run_path(str(SHARED / "judge.py"))
PRIVATE = Path(__file__).resolve().parent / ".judge"
RAW = ROOT / "data/finrate/raw"
TASKS = ("DR-QA", "EC-QA", "LT-QA")


def patient(provider, tries=8):
    """Codex reports a ChatGPT-subscription 429 as a failed turn, which the shared adapter treats as fatal. Retry
    those with backoff; every other error still stops the run, and finished verdicts stay cached either way."""
    reply = provider.reply

    def retrying(prompt, item):
        for attempt in range(tries):
            try:
                return reply(prompt, item)
            except RuntimeError as error:
                if "turn failed" not in str(error) or attempt == tries - 1:
                    raise
                time.sleep(min(300, 20 * 2 ** attempt) + random.random() * 5)
    provider.reply = retrying
    return provider


class ClaudeJudge:
    """The shared prompt through claude -p, constrained to the rubric's label/score pairs."""
    transport, billing = "claude-code", "subscription"

    def __init__(self, model, workers):
        from engine.extraction.claude_code import ClaudeCodeClient
        from engine.extraction.llm import PRICES

        self.name, self.workers = model, workers
        self.rates = tuple(Decimal(str(x)) for x in PRICES[model])
        self.reserve = self.price(30000, shared["MAX_OUTPUT"])
        self.client = ClaudeCodeClient()

    def price(self, inputs, outputs):
        return (inputs * self.rates[0] + outputs * self.rates[1]) / 1_000_000

    def reply(self, prompt, item):
        import asyncio
        from typing import Literal

        from pydantic import BaseModel, Field

        class Correct(BaseModel):
            label: Literal["Correct"]
            score: Literal[10]
            reason: str = Field(max_length=240)

        class Partial(BaseModel):
            label: Literal["Partial"]
            score: int = Field(ge=1, le=9)
            reason: str = Field(max_length=240)

        class Incorrect(BaseModel):
            label: Literal["Incorrect"]
            score: Literal[0]
            reason: str = Field(max_length=240)

        class Verdict(BaseModel):
            verdict: Correct | Partial | Incorrect

        r = asyncio.run(self.client.messages.parse(
            model=self.name, max_tokens=shared["MAX_OUTPUT"], system=prompt,
            messages=[{"role": "user", "content": json.dumps(item)}], output_format=Verdict,
            output_config={"effort": "low"}))
        if r.parsed_output is None:
            raise RuntimeError("Judge returned no verdict")
        inputs, outputs = r.usage.input_tokens, r.usage.output_tokens
        return r.parsed_output.verdict.model_dump_json(), inputs, outputs, self.price(inputs, outputs)


_provenance = shared["provenance"]


def provenance(provider):
    if isinstance(provider, ClaudeJudge):
        return {"model": provider.name, "transport": provider.transport, "billing": provider.billing,
                "model_source": "claude -p --model"}
    return _provenance(provider)


shared["grade"].__globals__["provenance"] = provenance  # the shared grade() checks cached provenance with it


def prefill(items, provider, directory, cap):
    """Grade uncached items concurrently into the shared cache, so grade() then only reads. Stops at the cap."""
    from concurrent.futures import ThreadPoolExecutor

    identity, spent, lock = provenance(provider), [Decimal(0)], __import__("threading").Lock()
    todo = sorted(k for k in items if not (directory / "cache" / (k + ".json")).exists())

    def one(key):
        with lock:
            if spent[0] + provider.reserve > cap:
                return "capped"
        start = time.monotonic()
        for _ in range(3):
            try:
                raw, inputs, outputs, cost = provider.reply(shared["PROMPT"], items[key])
            except Exception as error:  # left uncached; a rerun retries it
                return f"error {type(error).__name__}"
            with lock:
                spent[0] += cost
            shared["save"](directory / "cache" / (key + ".json"),
                           {**identity, "reply": raw, "input_tokens": inputs, "output_tokens": outputs,
                            "cost_usd": str(cost), "latency_ms": round((time.monotonic() - start) * 1000, 3)})
            return "ok"

    with ThreadPoolExecutor(provider.workers) as pool:
        outcomes = list(pool.map(one, todo))
    counts = {o: outcomes.count(o) for o in set(outcomes)}
    print(f"prefill: {len(items)} unique, {len(todo)} uncached: {counts}, list price USD {spent[0]:.2f}", flush=True)
    return spent[0]


def references(ids, raw=RAW):
    """q_id -> (question, reference) from the checksum-pinned Fin-RATE QA files."""
    found = {}
    for task in TASKS:
        name = f"qa/{task}.json"
        data = (raw / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA[name]:
            raise ValueError(f"{name} does not match the pinned checksum")
        for item in json.loads(data):
            if item["q_id"] in ids:
                points = item.get("key_points")
                if isinstance(points, str):
                    try:
                        points = ast.literal_eval(points)
                    except (ValueError, SyntaxError):  # a few are not list literals: keep the text as one point
                        points = [points]
                reference = item["answer"].strip()
                if points:
                    reference += "\n\nKey points:\n" + "\n".join(f"- {p}" for p in points)
                found[item["q_id"]] = (item["question"], reference)
    if set(found) != set(ids):
        raise ValueError("every frozen question needs exactly one reference")
    return found


def run(args, provider, raw=RAW, root=PRIVATE):
    ids, _, _ = finrate.population(args.split)
    refs = references(set(ids), raw)
    identity = provenance(provider)
    sources = {t: SHA[f"qa/{t}.json"] for t in TASKS}
    metadata = {**identity, "prompt_sha256": shared["digest"](shared["PROMPT"]), "split": args.split,
                "seed": args.seed, "source_sha256": hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest(),
                "reference": "Fin-RATE answer + key points"}
    if isinstance(provider, shared["Codex"]):
        if args.live and (not args.cap_usd.is_finite() or args.cap_usd <= 0):
            raise ValueError("Live subscription runs still require a positive cap")
        root = root / "codex"
    if isinstance(provider, ClaudeJudge):
        root = root / "claude-code"
    directory = root / provider.name / metadata["prompt_sha256"]
    labels_dir = directory / (args.window_version or "unwindowed")
    results = finrate.RESULTS / args.window_version / args.split if args.window_version else finrate.RESULTS
    items, assignments = {}, {}
    for arm in args.arms:
        if not arm or Path(arm).name != arm or arm in assignments:
            raise ValueError("Use distinct arm names without path components")
        records = finrate.load(results / arm / "answers.jsonl", arm, set(ids), args.window_version)
        keys = {}
        for q, record in records.items():
            candidate = record.get("answer", "")
            if not isinstance(candidate, str):
                raise ValueError(f"Invalid answer for {q}")
            if candidate.strip():
                question, reference = refs[q]
                item = {"question": question, "reference": reference, "candidate": candidate.strip()}
                key = shared["digest"](json.dumps(item, sort_keys=True))
                items[key] = item
                keys[q] = key
        assignments[arm] = (keys, finrate.shared.answers_hash(records))

    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cap = args.cap_usd
        if isinstance(provider, ClaudeJudge) and args.live:
            cap -= prefill(items, provider, directory, cap)
        verdicts = shared["grade"](items, provider, directory, cap, args.live, args.seed)
        for arm, (keys, checksum) in assignments.items():
            labels = {q: dict(verdicts[keys[q]]) if q in keys else
                      {"label": "Incorrect", "score": 0, "reason": "No answer."} for q in ids}
            for label in labels.values():
                label.update(identity)
            shared["save"](labels_dir / arm / (args.split + ".json"),
                           {"judge": metadata, "arm": arm, "answers_sha256": checksum, "labels": labels})
    print(f"--labels {labels_dir}")
    return labels_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arms", nargs="+")
    parser.add_argument("--split", choices=["dev", "retrieval", "test"], required=True)
    parser.add_argument("--window-version")
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--model", choices=["offline", *shared["CODEX_MODELS"], "claude-opus-5-5"], default="offline")
    parser.add_argument("--workers", type=int, choices=range(1, 17), default=2,
                        help="concurrent verdicts (default 2; Codex max 8, claude -p max 16)")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cap-usd", type=Decimal, default=Decimal(0))
    args = parser.parse_args()
    if not args.cap_usd.is_finite() or args.cap_usd < 0:
        parser.error("Use a finite nonnegative cap")
    if args.live and (args.model == "offline" or not args.cap_usd):
        parser.error("--live requires a real --model and positive --cap-usd")
    try:
        if args.model.startswith("claude-"):
            provider = ClaudeJudge(args.model, args.workers)
        else:
            provider = shared["select_provider"](args.model, min(args.workers, 4))
            provider.workers = min(args.workers, 8)
        if isinstance(provider, shared["Codex"]):
            patient(provider)
        run(args, provider)
    except (ValueError, RuntimeError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
