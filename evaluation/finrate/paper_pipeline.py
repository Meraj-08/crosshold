"""SUPPLEMENTARY Fin-RATE. Compare our arms with the Fin-RATE paper's own baselines (Jiang et al., KDD '26,
arXiv 2602.07294) on our frozen corpus and questions.

  answer    The paper's end-to-end RAG baseline: the top 5 whole chunks and its answer prompt (Appendix O.1), with
            either of two retrievers chosen from the paper, not from our results: `paper_rag` uses VF+R (finance
            embeddings, then bge-reranker-v2-m3), its best end-to-end retriever in Table 4; `paper_rag_bm25` uses
            BM25+R, its best retriever on DR-QA and LT-QA in Table 3. The answer model is ours, Sonnet 5.5 through
            claude -p at low effort, so only the pipeline differs from our arms.
  judge     The paper's judge prompt, verbatim from its repository (evaluation/qa_llm_judge.py at
            462bf294342fd1982c3a0fff69523fb4e2440fbd, create_kp_judge_prompt): gold answer plus key points,
            CORRECT / PARTIAL / INCORRECT / FAILURE. The paper fuses three judges (GPT-5, DeepSeek-V3.2,
            Qwen3-235B); we have none of them without API keys, so Opus 5.5 through claude -p is the only judge.
  report    The paper's metrics on both sides: Recall@K (any gold chunk in the top K), Precision@K, MRR, and
            accuracy = Correct / Total, with the paper's RAG subset (EC and LT questions with at most 5 gold chunks).

Gold and references stay in the evaluator. Answers, verdicts and caches go to ignored directories; `report` writes
results/finrate/paper_comparison_<split>.json.

  uv run python evaluation/finrate/paper_pipeline.py answer --arm paper_rag --split retrieval --live --cap-usd 60 --workers 8
  uv run python evaluation/finrate/paper_pipeline.py judge --split retrieval --live --cap-usd 90 --workers 12
  uv run python evaluation/finrate/paper_pipeline.py report --split retrieval
"""
import argparse
import asyncio
import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from evaluation.finrate import score as finrate  # noqa: E402
from evaluation.finrate.judge import references  # noqa: E402,F401  (checks the pinned QA files)

BASELINES = finrate.RESULTS / "paper_baselines"
CACHE = ROOT / ".cache/finrate-paper"
WINDOW = "finrate-bm25-v1"
OURS = ["hybrid", "hybrid_no_walk", "vector_filtered", "vector", "selfgraph_stock"]
PIPELINES = {"paper_rag": "VF+R", "paper_rag_bm25": "BM25+R"}
JUDGED = [*PIPELINES, "hybrid", "vector_filtered", "vector"]
PAPER_TOP_K = 5
# BM25 favours long chunks: its top 5 average ~140k input tokens (about $0.32 an answer at list price, against $0.11
# for VF+R), so it answers a fixed sample, chosen by hash before any answer existed. Every arm is also compared on it.
SAMPLE = {"paper_rag_bm25": 200}


def sample(ids, n):
    return sorted(ids, key=lambda q: hashlib.sha256(f"finrate-paper-sample:{q}".encode()).hexdigest())[:n]
ANSWER_MODEL, JUDGE_MODEL = "claude-sonnet-5-5", "claude-opus-5-5"
SOURCE = "https://github.com/jyd777/Fin-RATE/blob/462bf294342fd1982c3a0fff69523fb4e2440fbd/evaluation/qa_llm_judge.py"

# Appendix O.1, "Prompt for Generating LLM Answer in EC QA Test", without the Llama chat-template tokens.
ANSWER_SYSTEM = """You are a SEC filing financial analysis expert.
- Answer in English only.
- Output only the final answer. Do not include chain-of-thought or <think> sections."""
ANSWER_USER = """Question: {question}
Context: {content}
Based on the provided context, please answer the question.
Remember to output only the final answer."""

JUDGE_SYSTEM = "Follow the instructions in the user message. Put your complete response, in the required format, in the `response` field."


def load_judge_prompt():
    """create_kp_judge_prompt's template, verbatim, kept beside this file and checked against its hash. The paper sends
    the whole string, chat-template tokens included, as one message; so does this."""
    text = (Path(__file__).resolve().parent / "paper_judge_prompt.txt").read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != JUDGE_PROMPT_SHA256:
        raise ValueError("paper_judge_prompt.txt changed")
    return text


JUDGE_PROMPT_SHA256 = "73b2dd93d3b31b533c2ef6bb86785b7f03f771e02b2da408dca994d5898c3bcc"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


class Claude:
    def __init__(self, model, workers, cap):
        from engine.extraction.claude_code import ClaudeCodeClient
        from engine.extraction.llm import PRICES
        self.model, self.workers, self.cap = model, workers, Decimal(cap)
        self.rates = tuple(Decimal(str(x)) for x in PRICES[model])
        self.client = ClaudeCodeClient(retries=3)
        self.spent, self.lock = Decimal(0), threading.Lock()

    def price(self, inputs, outputs):
        return (inputs * self.rates[0] + outputs * self.rates[1]) / 1_000_000

    def call(self, system, user, schema, reserve):
        with self.lock:
            if self.spent + reserve > self.cap:
                return None
        start = time.monotonic()
        r = asyncio.run(self.client.messages.parse(model=self.model, max_tokens=8000, system=system,
                                                   messages=[{"role": "user", "content": user}], output_format=schema,
                                                   output_config={"effort": "low"}))
        if r.parsed_output is None:
            raise RuntimeError(f"no structured output ({r.stop_reason})")
        cost = self.price(r.usage.input_tokens, r.usage.output_tokens)
        with self.lock:
            self.spent += cost
        return {"output": r.parsed_output.model_dump(), "input_tokens": r.usage.input_tokens,
                "output_tokens": r.usage.output_tokens, "cost_usd": float(cost), "model": self.model,
                "transport": "claude-code", "latency_ms": round((time.monotonic() - start) * 1000)}


def cached_map(fn, jobs, directory, workers):
    """jobs: key -> payload. Runs fn on uncached keys concurrently; returns key -> cached result."""
    directory.mkdir(parents=True, exist_ok=True)
    todo = [k for k in sorted(jobs) if not (directory / f"{k}.json").exists()]
    outcomes = []

    def one(key):
        try:
            result = fn(jobs[key])
        except Exception as error:  # left uncached; a rerun retries it
            return f"error {type(error).__name__}: {str(error)[:120]}"
        if result is None:
            return "capped"
        tmp = directory / f"{key}.tmp"
        tmp.write_text(json.dumps(result))
        tmp.replace(directory / f"{key}.json")
        return "ok"

    with ThreadPoolExecutor(workers) as pool:
        for i, outcome in enumerate(pool.map(one, todo), 1):
            outcomes.append(outcome)
            if i % 50 == 0:
                print(f"  {i}/{len(todo)}", flush=True)
    counts = {}
    for o in outcomes:
        counts[o] = counts.get(o, 0) + 1
    print(f"{len(jobs)} jobs, {len(todo)} uncached: {counts}", flush=True)
    return {k: json.loads((directory / f"{k}.json").read_text()) for k in jobs if (directory / f"{k}.json").exists()}


def corpus():
    if finrate.corpus_meta() is None:
        raise SystemExit("build the corpus first: make freeze DATASET=finrate")
    return {r["passage_id"]: r for r in map(json.loads, (ROOT / "data/finrate/corpus.jsonl").open(encoding="utf-8"))}


def questions(ids):
    out = {}
    for line in (ROOT / "data/finrate/questions.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        if row["question_id"] in ids:
            out[row["question_id"]] = row["question"]
    if set(out) != set(ids):
        raise SystemExit("questions.jsonl is missing questions")
    return out


def rankings(split, name):
    path = BASELINES / split / f"{name}.jsonl"
    return {r["question_id"]: r["passage_ids"] for r in map(json.loads, path.open(encoding="utf-8"))}


def answer(args):
    from pydantic import BaseModel

    class Answer(BaseModel):
        answer: str

    ids, _, _ = finrate.population(args.split)
    texts, qs, ranked = corpus(), questions(set(ids)), rankings(args.split, PIPELINES[args.arm])
    llm = Claude(ANSWER_MODEL, args.workers, args.cap_usd if args.live else 0)
    if args.arm in SAMPLE and args.split == "retrieval":
        ids = [q for q in ids if q in set(sample(ids, SAMPLE[args.arm]))]
    jobs, by_q = {}, {}
    for q in ids:
        top = ranked[q][:PAPER_TOP_K]
        # Each chunk is given with its source title (company, filing date, form, section), as the paper shows them.
        content = "\n\n".join(f"[{texts[p]['section']}]\n{texts[p]['text']}" for p in top)
        user = ANSWER_USER.format(question=qs[q], content=content)
        key = digest([ANSWER_MODEL, "low", ANSWER_SYSTEM, user])
        jobs[key], by_q[q] = (user, top), key
    reserve = llm.price(120_000, 2_000)
    done = cached_map(lambda job: llm.call(ANSWER_SYSTEM, job[0], Answer, reserve), jobs,
                      CACHE / "answers" / ANSWER_MODEL, args.workers)
    out = BASELINES / args.split / "answers" / f"{args.arm}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for q in ids:  # only answered questions: a capped or failed one is absent, never an empty answer
            key = by_q[q]
            r = done.get(key)
            if r:
                f.write(json.dumps({"question_id": q, "arm": args.arm, "passage_ids": jobs[key][1],
                                    "answer": r["output"]["answer"],
                                    **{k: r[k] for k in ("input_tokens", "output_tokens", "cost_usd", "latency_ms",
                                                         "model", "transport")}}) + "\n")
    print(f"answered {sum(by_q[q] in done for q in ids)}/{len(ids)}, list price USD {llm.spent:.2f} -> {out}")


def answers(split, arm):
    if arm in PIPELINES:
        path = BASELINES / split / "answers" / f"{arm}.jsonl"
    else:
        path = finrate.RESULTS / WINDOW / split / arm / "answers.jsonl"
    return {r["question_id"]: r for r in map(json.loads, path.open(encoding="utf-8"))}


def raw_references(ids):
    return {q: (answer, points) for q, (_, answer, points) in paper_items(ids).items()}


def paper_items(ids):
    """Question, gold answer and key points from the checksum-pinned QA files."""
    import ast
    from datasets.finrate.adapter import SHA
    found = {}
    for task in ("DR-QA", "EC-QA", "LT-QA"):
        name = f"qa/{task}.json"
        data = (ROOT / "data/finrate/raw" / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA[name]:
            raise ValueError(f"{name} does not match the pinned checksum")
        for item in json.loads(data):
            if item["q_id"] in ids:
                points = item.get("key_points") or []
                if isinstance(points, str):
                    try:
                        points = ast.literal_eval(points)
                    except (ValueError, SyntaxError):
                        points = [points]
                found[item["q_id"]] = (item["question"], item["answer"], [p for p in points if isinstance(p, str) and p.strip()])
    return found


def judge_prompt(question, gold_answer, generated_answer, key_points):
    kp_block = "\n".join(f"{i}. {kp}" for i, kp in enumerate(key_points, 1)) if key_points else "(none)"
    return load_judge_prompt().format(question=question, gold_answer=gold_answer,
                                      generated_answer=generated_answer, kp_block=kp_block)


VERDICT = re.compile(r"VERDICT:\s*(CORRECT|INCORRECT|PARTIAL|FAILURE|ERROR)", re.IGNORECASE)  # the paper's parser


def verdict(text):
    m = VERDICT.search(text or "")
    return m.group(1).upper() if m else None


def judge(args):
    from pydantic import BaseModel

    class Reply(BaseModel):
        response: str

    ids, _, _ = finrate.population(args.split)
    qs, refs = questions(set(ids)), raw_references(set(ids))
    llm = Claude(JUDGE_MODEL, args.workers, args.cap_usd if args.live else 0)
    jobs = {}
    for arm in args.arms:
        for q, record in answers(args.split, arm).items():
            generated = (record.get("answer") or "").strip()
            if generated:
                prompt = judge_prompt(qs[q], refs[q][0], generated, refs[q][1])
                jobs[digest([JUDGE_MODEL, "low", JUDGE_SYSTEM, prompt])] = prompt
    reserve = llm.price(12_000, 3_000)
    cached_map(lambda prompt: llm.call(JUDGE_SYSTEM, prompt, Reply, reserve), jobs,
               CACHE / "judge" / JUDGE_MODEL / JUDGE_PROMPT_SHA256, args.workers)
    print(f"list price USD {llm.spent:.2f}")


def labels(split, arm, ids, qs, refs):
    """q -> CORRECT / PARTIAL / INCORRECT / FAILURE, or None when not answered or not judged yet. An empty answer is a
    FAILURE."""
    out, records = {}, answers(split, arm)
    directory = CACHE / "judge" / JUDGE_MODEL / JUDGE_PROMPT_SHA256
    for q in ids:
        if q not in records:
            out[q] = None
            continue
        generated = (records.get(q, {}).get("answer") or "").strip()
        if not generated:
            out[q] = "FAILURE"
            continue
        key = digest([JUDGE_MODEL, "low", JUDGE_SYSTEM, judge_prompt(qs[q], refs[q][0], generated, refs[q][1])])
        path = directory / f"{key}.json"
        out[q] = verdict(json.loads(path.read_text())["output"]["response"]) if path.exists() else None
    return out


def retrieval_metrics(ranked, gold):
    """The paper's definitions (Section 4.2.2): Recall@K = any gold chunk in the top K; Precision@K = gold share of
    the top K; MRR over the top 10. Plus ours: share of gold found and the complete chain, both at 10."""
    out = {}
    for k in (1, 5, 10):
        out[f"R@{k}"] = float(bool(set(ranked[:k]) & gold))
        out[f"P@{k}"] = len(set(ranked[:k]) & gold) / k
    out["MRR"] = next((1 / r for r, p in enumerate(ranked[:10], 1) if p in gold), 0.0)
    out["gold_recall@10"] = len(set(ranked[:10]) & gold) / len(gold)
    out["chain@10"] = float(gold <= set(ranked[:10]))
    return out


def accuracy_table(arms, groups, population_name, population, verdicts, versus=None):
    from evaluation.finmultihopqa import score as shared
    block = {}
    for arm in arms:
        block[arm] = {}
        for group, qids in groups.items():
            qids = [q for q in qids if q in set(population)]
            got = [verdicts[arm][q] for q in qids]
            judged = [v for v in got if v]
            correct = sum(v == "CORRECT" for v in judged)
            block[arm][group] = {
                "n": len(qids), "judged": len(judged),
                **{lab.lower(): sum(v == lab for v in judged) for lab in ("CORRECT", "PARTIAL", "INCORRECT", "FAILURE")},
                "accuracy": round(100 * correct / len(judged), 2) if judged else None,
                "ci95": [round(100 * x, 2) for x in shared.wilson(correct, len(judged))] if judged else None}
    pairs = block["paired"] = {}
    for a in arms:
        for b in arms:
            if a <= b or (versus and versus not in (a, b)):
                continue
            for group, qids in groups.items():
                qids = [q for q in qids if q in set(population) and verdicts[a][q] and verdicts[b][q]]
                xa = [float(verdicts[a][q] == "CORRECT") for q in qids]
                xb = [float(verdicts[b][q] == "CORRECT") for q in qids]
                pairs.setdefault(f"{a} - {b}", {})[group] = shared.paired(
                    xa, xb, shared.BOOTSTRAP_REPS, f"{shared.BOOTSTRAP_SEED}|finrate-paper|{population_name}|{a}|{b}|{group}")
    return block


def report(args):
    ids, tasks, gold = finrate.population(args.split)
    subset = [q for q in ids if tasks[q] == "DR-QA" or len(gold[q]) <= 5]
    meta = json.loads((BASELINES / args.split / "meta.json").read_text())
    retrievers = {name: rankings(args.split, name) for name in
                  ["BM25", "BM25+R", "VM", "VM+R", "VF", "VF+R", "Hybrid", "Hybrid+R"]}
    for arm in OURS:
        retrievers[arm] = {q: r["passage_ids"] for q, r in answers(args.split, arm).items()}
    groups = {"all": ids, **{t: [q for q in ids if tasks[q] == t] for t in ("DR-QA", "EC-QA", "LT-QA")}}
    out = {"dataset": "finrate", "status": "SUPPLEMENTARY — no official test split", "split": args.split,
           "paper": "Jiang et al., Fin-RATE, KDD '26, arXiv 2602.07294",
           "baseline_retrievers": meta, "answer_model": ANSWER_MODEL,
           "paper_pipelines": {arm: {"retriever": r, "top_k_chunks": PAPER_TOP_K, "prompt": "Appendix O.1"} for arm, r in PIPELINES.items()},
           "judge": {"model": JUDGE_MODEL, "transport": "claude-code", "effort": "low", "prompt_source": SOURCE,
                     "prompt_sha256": JUDGE_PROMPT_SHA256,
                     "note": "the paper fuses GPT-5, DeepSeek-V3.2 and Qwen3-235B; this is a single Opus judge"},
           "rag_subset": {"rule": "DR-QA, plus EC-QA and LT-QA with at most 5 gold chunks (paper Section 4.3.4)",
                          "questions": len(subset)},
           "retrieval": {}, "accuracy": {}}
    for name, ranked in retrievers.items():
        out["retrieval"][name] = {}
        for group, qids in groups.items():
            rows = [retrieval_metrics(ranked.get(q, []), set(gold[q])) for q in qids]
            out["retrieval"][name][group] = {m: round(100 * sum(r[m] for r in rows) / len(rows), 2) for m in rows[0]}
    qs, refs = questions(set(ids)), raw_references(set(ids))
    verdicts = {arm: labels(args.split, arm, ids, qs, refs) for arm in args.arms}
    sampled = sample(ids, SAMPLE["paper_rag_bm25"])
    out["sample"] = {"rule": "first 200 held-out questions by SHA-256 of 'finrate-paper-sample:<q_id>'",
                     "questions": len(sampled)}
    for population_name, population in (("held_out", ids), ("rag_subset", subset), ("sample", sampled)):
        out["accuracy"][population_name] = accuracy_table(args.arms, groups, population_name, population, verdicts)
    costs = {}
    for arm in args.arms:
        rs = [r for r in answers(args.split, arm).values() if r.get("cost_usd") is not None]
        if rs:
            costs[arm] = {"answers": len(rs), "mean_cost_usd": round(sum(r["cost_usd"] for r in rs) / len(rs), 5),
                          "mean_input_tokens": round(sum(r["input_tokens"] for r in rs) / len(rs))}
    out["answer_costs"] = costs
    path = finrate.RESULTS / f"paper_comparison_{args.split}.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("answer", "judge", "report"):
        p = sub.add_parser(name)
        p.add_argument("--split", default="retrieval", choices=["dev", "retrieval"])
        if name == "answer":
            p.add_argument("--arm", choices=list(PIPELINES), default="paper_rag")
        else:
            p.add_argument("--arms", nargs="+", default=JUDGED)
        if name != "report":
            p.add_argument("--live", action="store_true")
            p.add_argument("--cap-usd", type=Decimal, default=Decimal(0))
            p.add_argument("--workers", type=int, choices=range(1, 17), default=8)
    args = ap.parse_args()
    if getattr(args, "live", False) and args.cap_usd <= 0:
        ap.error("--live needs a positive --cap-usd")
    {"answer": answer, "judge": judge, "report": report}[args.command](args)


if __name__ == "__main__":
    main()
