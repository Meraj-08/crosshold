"""Score saved FinMultiHopQA runs: retrieval, citations, error types, cost and latency.

Usage: uv run python evaluation/finmultihopqa/score.py --split {dev,retrieval,test} ARM [ARM ...]
Reads  results/finmultihopqa/<arm>/answers.jsonl (contracts/README.md section 4) and
       datasets/finmultihopqa/frozen/ (question ids and gold passages).
Writes nothing unless --out or --per-question is given. Standard library only, no model calls.

Definitions, options and the choices still to be confirmed are in evaluation/finmultihopqa/README.md.
This module loads the gold passages. Nothing that retrieves or answers may import it, and nothing
it writes contains a gold passage id.
"""
import argparse, hashlib, json, math, random, re, subprocess, sys
from collections import Counter
from pathlib import Path
from statistics import mean, stdev

ROOT = Path(__file__).resolve().parent.parent.parent
DATASET = "finmultihopqa"
FROZEN = ROOT / "datasets" / DATASET / "frozen"
RESULTS = ROOT / "results" / DATASET
SPLITS = {"dev": ("dev_ids.json", "tuning questions, never reported"),
          "retrieval": ("retrieval_ids.json", "reported questions"),
          "test": ("test_ids.json", "balanced subset of the reported questions")}
SECTOR = {"COP": "Energy", "CVX": "Energy", "XOM": "Energy", "DUK": "Utilities", "NEE": "Utilities",
          "SO": "Utilities", "DIS": "Communication Services", "GM": "Consumer Discretionary"}
DIMENSIONS = ["question_type", "hop_count", "topology", "sector", "label_status"]
# The year in a file name is the benchmark's label, and for some files it is not the fiscal year. That was
# established from EDGAR filing records; label_audit.py shows the evidence that is in the corpus itself.
# The label is never changed here; these constants only group the questions.
SHIFTED_2022 = ("COP", "CVX", "DUK", "GM", "NEE", "SO", "XOM")   # their <ticker>_10k_2022.pdf is the fiscal 2021 10-K
SAME_FILING = ("DIS_10k_2023.pdf", "DIS_10k_2024.pdf")            # two text extractions of Disney's fiscal 2024 10-K
TWINS = Path(__file__).resolve().parent / "twins.json"            # passage pairs of SAME_FILING with the same content
QUESTION_ID = re.compile(r"(qualitative|quantitative)_(\d)hop_(cross_company|cross_year|intra_doc)(?:_type\d)?-\d+$")
PASSAGE_ID = re.compile(r"([A-Z.\-]+)_10k_(\d{4})\.pdf\|")
CAUSES = ["wrong_company", "wrong_fiscal_year", "missing_evidence"]
OUTCOMES = ["complete", "incomplete_chain"] + CAUSES
# Metric name -> "binary" (0 or 1 per question, Wilson interval) or "mean" (a number per question, t interval).
RETRIEVAL_METRICS = {"recall": "mean", "mrr": "mean", "chain": "binary",
                     **{f"outcome_{o}": "binary" for o in OUTCOMES[1:]}, **{f"miss_{c}": "mean" for c in CAUSES}}
# Shown beside the strict figures, never in place of them: a passage counts for its twin (see TWINS).
TWIN_METRICS = {"recall_twin": "mean", "chain_twin": "binary"}
# How the two keys with "wrong_fiscal_year" in them are worded for readers. The keys keep their names.
WORDING = {"wrong_fiscal_year": "right company, another filing"}
CITATION_METRICS = {"citation_recall": "mean", "citation_precision": "mean", "citation_chain": "binary",
                    "citation_unretrieved": "binary"}
COST_FIELDS = ["cost_usd", "input_tokens", "output_tokens", "latency_ms"]
BUILD_FIELDS = {"cost_usd": "cost_usd", "input_tokens": "input_tokens", "output_tokens": "output_tokens",
                "seconds": "latency_ms"}  # graph build totals -> the per-question field they are spread into
Z = 1.959963984540054  # 97.5th percentile of the normal distribution: every interval is 95%
BOOTSTRAP_REPS, BOOTSTRAP_SEED = 2000, 20261213   # paired bootstrap between arms: resamples of the questions, and its fixed seed
DISCRETE_MAX = 64      # up to this many distinct differences, a resample is drawn as counts per value instead of question by question
# Failure causes that can be read off retrieval, in the order they are reported, and the two that need a judge's reading
# of the answer. "wrong_year" is outcome_wrong_fiscal_year: the right company, another filing.
FAILURE_CAUSES = {"wrong_company": "wrong_company", "wrong_fiscal_year": "wrong_year", "missing_evidence": "missing_evidence",
                  "incomplete_chain": "incomplete_chain"}
JUDGE_DEPENDENT_CAUSES = ("incompatible_definition", "calculation_error")
EXACT_MAX = 15         # the paired test enumerates sign flips exactly up to this many non-zero differences


class ScoreError(Exception):
    """The input cannot be scored as asked. Nothing is reported."""


ANSWER_METRICS = {"answer_correct": "binary", "answer_partial": "binary", "answer_score": "mean"}


def answers_hash(records):
    answers = {q: record.get("answer") for q, record in records.items()}
    return hashlib.sha256(json.dumps(answers, sort_keys=True).encode()).hexdigest()


def answer_metrics(verdict):
    if not isinstance(verdict, dict):
        raise ScoreError("Expected a judge verdict")
    label, value = verdict.get("label"), verdict.get("score")
    if type(value) is not int or not 0 <= value <= 10:
        raise ScoreError("Expected integer judge score from 0 to 10")
    expected = "Correct" if value == 10 else "Incorrect" if value == 0 else "Partial"
    if label != expected:
        raise ScoreError("Inconsistent answer label and score")
    return {"answer_correct": int(label == "Correct"), "answer_partial": int(label == "Partial"),
            "answer_score": value}


def apply_labels(directory, result, arm, records, rows):
    path = Path(directory) / arm / (result["split"] + ".json")
    data = read_json(path)
    judge, labels = data["judge"], data["labels"]
    if (data["arm"] != arm or judge["split"] != result["split"] or set(labels) != set(rows)
            or data["answers_sha256"] != answers_hash(records)):
        raise ScoreError(f"{path}: labels do not match this run")
    if result.setdefault("judge", judge) != judge:
        raise ScoreError("Cannot compare arms with different judges, prompts, seeds or sources")
    for q, row in rows.items():
        metrics = answer_metrics(labels[q])
        if not records.get(q, {}).get("answer", "").strip() and metrics["answer_score"]:
            raise ScoreError(f"{path}: a missing answer must score zero")
        row["values"].update(metrics)


# ---- statistics ----

def rnd(x):
    return None if x is None else round(x, 6)

def t_critical(df):
    """Two-sided 95% critical value of Student's t (Cornish-Fisher expansion: within 0.01 from 3 degrees
    of freedom up, 1% low at 2 and 11% low at 1, so an interval from two questions is too narrow)."""
    z = Z
    return (z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)
            + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * df**3)
            + (79 * z**9 + 776 * z**7 + 1482 * z**5 - 1920 * z**3 - 945 * z) / (92160 * df**4))

def mean_ci(xs, low=None, high=None):
    """95% t interval for the mean, clipped to [low, high]. None with fewer than two values."""
    if len(xs) < 2:
        return None
    m, half = mean(xs), t_critical(len(xs) - 1) * stdev(xs) / math.sqrt(len(xs))
    lo, hi = m - half, m + half
    return [rnd(lo if low is None else max(low, lo)), rnd(hi if high is None else min(high, hi))]

def wilson(k, n):
    """95% Wilson score interval for k successes in n."""
    centre, half = (k + Z * Z / 2) / (n + Z * Z), Z * math.sqrt(k * (n - k) / n + Z * Z / 4) / (n + Z * Z)
    return [rnd(max(0.0, centre - half)), rnd(min(1.0, centre + half))]

def quantile(xs, p):
    """Quantile p of sorted xs, linear interpolation between order statistics."""
    h = (len(xs) - 1) * p
    lo = math.floor(h)
    return xs[lo] + (h - lo) * (xs[min(lo + 1, len(xs) - 1)] - xs[lo])

def quantile_ci(xs, p):
    """95% distribution-free interval for quantile p of sorted xs: the order statistics that the exact
    binomial count of values below the quantile puts at most 2.5% beyond, on each side.
    A bound is None when the sample is too small to place it (the top of p95 needs 72 values)."""
    n = len(xs)
    pmf = [math.exp(math.lgamma(n + 1) - math.lgamma(j + 1) - math.lgamma(n - j + 1)
                    + j * math.log(p) + (n - j) * math.log(1 - p)) for j in range(n + 1)]
    lo, below = 0, 0.0
    while lo < n and below + pmf[lo] <= 0.025:   # P(fewer than lo + 1 values below the quantile)
        below += pmf[lo]
        lo += 1
    hi, above = n + 1, 0.0
    while hi > 1 and above + pmf[hi - 1] <= 0.025:   # P(at least hi - 1 values below the quantile)
        above += pmf[hi - 1]
        hi -= 1
    return [rnd(xs[lo - 1]) if lo >= 1 else None, rnd(xs[hi - 1]) if hi <= n else None]

def sign_flip_p(d):
    """Two-sided paired randomization test that the mean difference is zero. Under the null each
    difference is as likely to have either sign. Exact up to EXACT_MAX non-zero differences, normal
    approximation beyond. On 0/1 metrics this is McNemar's test."""
    d = [x for x in d if x]
    if not d:
        return 1.0
    observed = abs(sum(d))
    if len(d) > EXACT_MAX:
        return math.erfc(observed / math.sqrt(2 * sum(x * x for x in d)))
    sums = {0.0: 1}
    for x in d:
        nxt = {}
        for s, count in sums.items():
            for t in (round(s + x, 9), round(s - x, 9)):
                nxt[t] = nxt.get(t, 0) + count
        sums = nxt
    return sum(count for s, count in sums.items() if abs(s) >= observed - 1e-9) / 2 ** len(d)

def bootstrap_ci(d, reps, seed):
    """95% percentile interval for the mean of the paired differences `d`, from `reps` resamples of the
    questions with replacement. `seed` fixes the resamples, so the interval is the same on every run.
    With few distinct differences a resample is drawn as how many times each value comes up, which is
    the same distribution as drawing question by question and far cheaper. None with fewer than two."""
    n = len(d)
    if n < 2 or reps < 1:
        return None
    rng, values = random.Random(seed), sorted(Counter(d).items())
    if len(values) == 1:
        return [rnd(d[0]), rnd(d[0])]
    means = []
    for _ in range(reps):
        if len(values) <= DISCRETE_MAX:
            total, left, mass = 0.0, n, n
            for value, count in values[:-1]:   # a multinomial draw, one conditional binomial at a time
                drawn = rng.binomialvariate(left, count / mass) if left else 0
                total, left, mass = total + value * drawn, left - drawn, mass - count
            means.append((total + values[-1][0] * left) / n)
        else:
            means.append(sum(rng.choices(d, k=n)) / n)
    means.sort()
    return [rnd(quantile(means, 0.025)), rnd(quantile(means, 0.975))]

def paired(a, b, reps=0, seed=None):
    """Arm a minus arm b on the same questions, in the same order. With `reps`, also a paired bootstrap interval."""
    d = [x - y for x, y in zip(a, b)]
    p = sign_flip_p(d)
    out = {"mean_diff": rnd(mean(d)), "ci95": mean_ci(d), "p": p,
           "a_higher": sum(x > 0 for x in d), "tied": sum(x == 0 for x in d), "b_higher": sum(x < 0 for x in d),
           "verdict": "tie" if p >= 0.05 else "a_higher" if sum(d) > 0 else "b_higher"}
    if reps:
        out["bootstrap_ci95"] = bootstrap_ci(d, reps, seed)
    return out


# ---- frozen population and answers ----

def engine_state():
    """{"commit", "dirty"} of the code that is scoring, or both None outside a git checkout. (The scorer stays
    free of imports from engine/, so this repeats four lines of engine/manifest.py.)"""
    try:
        git = lambda *args: subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout
        return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(git("status", "--porcelain", "--", "engine", "evaluation").strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}

def run_summary(answers_path):
    """What the manifest beside an arm's answers says about how they were made, or None without one."""
    path = Path(answers_path).parent / "manifest.json"
    if not path.is_file():
        return None
    manifest = read_json(path)
    keep = ("model", "prompt_sha256", "context_budget", "top_k", "retrieve", "stand_in", "engine_commits", "engine_dirty", "complete")
    return {"manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), **{k: manifest.get(k) for k in keep}}

def portable(path):
    """A path that is safe to save and share: relative to the repository when the file is inside it,
    otherwise only <results directory>/<arm>/answers.jsonl. Never absolute, so a saved result does
    not carry anyone's home directory."""
    path = Path(path).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return Path(*path.parts[-3:]).as_posix()

def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise ScoreError(f"{path}: cannot read ({e})")

def filing(passage_id):
    """(company, year label) of a passage id, or None for an id that is not in the corpus format."""
    m = PASSAGE_ID.match(passage_id)
    return (m.group(1), int(m.group(2))) if m else None

def label_status(gold_ids):
    """Whether a question's gold passages sit in files whose year label is off, or in the filing that is
    in the corpus twice. In the frozen slice no question is in both groups; "both" exists for completeness."""
    files = {p.split("|")[0] for p in gold_ids}
    shifted = bool(files & {f"{ticker}_10k_2022.pdf" for ticker in SHIFTED_2022})
    doubled = bool(files & set(SAME_FILING))
    return "both" if shifted and doubled else "seven_2022" if shifted else "disney_2023_2024" if doubled else "correct"

def features(question_id, gold_ids):
    """Breakdown keys of a question: type, hops and topology from its id; sector and label status from its
    gold passages' files."""
    m = QUESTION_ID.match(question_id)
    if not m:
        raise ScoreError(f"question id {question_id!r} does not have the FinMultiHopQA form")
    sectors = {SECTOR.get((filing(p) or [None])[0], "Unknown") for p in gold_ids}
    return {"question_type": m.group(1), "hop_count": m.group(2), "topology": m.group(3),
            "sector": sectors.pop() if len(sectors) == 1 else "Mixed", "label_status": label_status(gold_ids)}

def load_twins(path=TWINS):
    """{passage_id: the id that stands for it and its twin}, from the evaluator's twin map. A passage is in
    at most one pair, and a pair joins the two files of SAME_FILING and nothing else."""
    pairs = read_json(path).get("pairs")
    stands_for = {}
    for pair in pairs if isinstance(pairs, list) else [None]:
        if (not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) for p in pair)
                or {p.split("|")[0] for p in pair} != set(SAME_FILING) or set(pair) & set(stands_for)):
            raise ScoreError(f"{path}: not a twin map: every pair must join one passage of each of {' and '.join(SAME_FILING)}, once")
        stands_for[pair[0]] = stands_for[pair[1]] = min(pair)
    return stands_for

def load_population(split, frozen=FROZEN):
    """The question ids of one split, the gold passages, and the ids that must not appear next to them."""
    if split not in SPLITS:
        raise ScoreError(f"split must be one of {', '.join(SPLITS)}; got {split!r}")
    frozen = Path(frozen)
    gold, ids = read_json(frozen / "gold_passages.json"), read_json(frozen / SPLITS[split][0])
    other_name = "retrieval" if split == "dev" else "dev"
    other = set(read_json(frozen / SPLITS[other_name][0]))
    bad = [q for q in ids if not gold.get(q)] + sorted(set(ids) & other)
    if bad or len(set(ids)) != len(ids):
        raise ScoreError(f"{frozen}: the {split} ids are not a clean population (first problem: {(bad or ids)[0]})")
    return ids, gold, (other_name, other)

def load_answers(path, arm, split, ids, gold, other, retrieval_only=False):
    """One arm's answers for the split, keyed by question id, and how many valid records lie outside it.
    Raises ScoreError on anything that would mix populations or that breaks the answer contract."""
    path, wanted, other_name, records, seen, ignored = Path(path), set(ids), other[0], {}, set(), 0
    if not path.is_file():
        raise ScoreError(f"{path}: no answers file for arm {arm!r}")
    # Split on "\n" only: str.splitlines() would also break inside an answer that holds U+2028 or the like.
    for number, line in enumerate(path.read_text().split("\n"), 1):
        if not line.strip():
            continue
        def refuse(why):
            raise ScoreError(f"{path}:{number}: {why}")
        try:
            r = json.loads(line)
        except ValueError as e:
            refuse(f"not JSON ({e})")
        q = r.get("question_id") if isinstance(r, dict) else None
        if not isinstance(q, str) or q not in gold:
            refuse(f"question {q!r} is not in the frozen slice")
        if q in other[1]:
            refuse(f"{q} is a {other_name} question; refusing to mix {other_name} questions into a {split} score")
        if q in seen:
            refuse(f"second record for {q}; an arm answers each question once")
        seen.add(q)
        if r.get("dataset") != DATASET or r.get("arm") != arm:
            refuse(f"record is for dataset {r.get('dataset')!r}, arm {r.get('arm')!r}; expected {DATASET!r}, {arm!r}")
        for field in ["passage_ids"] + ([] if retrieval_only else ["citations"]):
            if not isinstance(r.get(field), list) or not all(isinstance(p, str) for p in r[field]):
                refuse(f"{field} must be a list of passage ids")
        for field in COST_FIELDS:
            v = r.get(field)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                refuse(f"{field} must be a number of at least zero; got {v!r}")
        if q in wanted:
            records[q] = r
        else:
            ignored += 1
    return records, ignored


# ---- per-question scoring ----

def score_question(question_id, gold_ids, record, k=10, retrieval_only=False, twins=None):
    """Every per-question value for one arm. `record` is None when the arm has no answer for the
    question: it then scores as an empty retrieval with no citations, and has no cost.
    `twins` (from load_twins) only feeds recall_twin and chain_twin; nothing else looks at it."""
    gold = set(gold_ids)
    top = (record["passage_ids"] if record else [])[:k]  # ranked best first, as returned
    hit = gold & set(top)
    values = {"recall": len(hit) / len(gold),
              "mrr": next((1 / rank for rank, p in enumerate(top, 1) if p in gold), 0.0),
              "chain": float(hit == gold)}
    reached = {filing(p) for p in top} - {None}
    companies = {f[0] for f in reached}
    def cause(filings):
        """Why gold from these filings was not retrieved."""
        if not top or reached & filings:
            return "missing_evidence"       # the right filing was reached, or nothing came back at all
        if companies & {f[0] for f in filings if f}:
            return "wrong_fiscal_year"      # the right company, in another year
        return "wrong_company"
    missed = Counter(cause({filing(p)}) for p in gold - hit)
    values.update({f"miss_{c}": missed[c] / len(gold) for c in CAUSES})
    outcome = ("complete" if hit == gold else "incomplete_chain" if hit else cause({filing(p) for p in gold}))
    values.update({f"outcome_{o}": float(o == outcome) for o in OUTCOMES[1:]})
    stands_for = lambda p: (twins or {}).get(p, p)   # twin-aware: gold that holds both twins needs only one of them
    gold_kinds, top_kinds = {stands_for(p) for p in gold}, {stands_for(p) for p in top}
    values.update({"recall_twin": len(gold_kinds & top_kinds) / len(gold_kinds), "chain_twin": float(gold_kinds <= top_kinds)})
    if not retrieval_only:
        cited = set(record["citations"]) if record else set()
        values.update({"citation_recall": len(gold & cited) / len(gold),
                       "citation_precision": len(gold & cited) / len(cited) if cited else 0.0,
                       "citation_chain": float(gold <= cited),
                       "citation_unretrieved": float(bool(cited - set(record["passage_ids"]))) if record else 0.0})
    return {"present": record is not None, "outcome": outcome, "values": values,
            "cost": {f: record[f] for f in COST_FIELDS} if record else None}


# ---- summaries ----

def summarize(rows, kinds, share=None):
    """One group of questions for one arm: every metric over all of them, cost over the answered ones."""
    out = {"n": len(rows), "metrics": {}}
    for name, kind in kinds.items():
        xs = [r["values"][name] for r in rows]
        upper = 10.0 if name == "answer_score" else 1.0
        out["metrics"][name] = {"mean": rnd(mean(xs)),
                                "ci95": wilson(sum(xs), len(xs)) if kind == "binary" else mean_ci(xs, 0.0, upper)}
    costs = [r["cost"] for r in rows if r["cost"]]
    if costs:
        out["cost"] = {"n": len(costs)}
        for field in COST_FIELDS:
            xs = sorted(c[field] for c in costs)
            s = {"mean": rnd(mean(xs)), "ci95": mean_ci(xs, 0.0), "total": rnd(sum(xs))}
            if field == "latency_ms":
                for name, p in (("median", 0.5), ("p95", 0.95)):
                    s[name], s[name + "_ci95"] = rnd(quantile(xs, p)), quantile_ci(xs, p)
            if share and field in share:
                s["mean_with_build"] = rnd(mean(xs) + share[field])
            out["cost"][field] = s
    return out

def compare(rows_a, rows_b, kinds, reps=0, seed=""):
    """Arm a against arm b on one group of questions. Cost is compared where both arms answered.
    `seed` names the pair and the group; each figure gets its own resamples from it."""
    out = {"n": len(rows_a), "metrics": {m: paired([r["values"][m] for r in rows_a], [r["values"][m] for r in rows_b],
                                                   reps, f"{seed}|{m}") for m in kinds}}
    both = [(a["cost"], b["cost"]) for a, b in zip(rows_a, rows_b) if a["cost"] and b["cost"]]
    if both:
        out["cost"] = {"n": len(both), **{f: paired([a[f] for a, _ in both], [b[f] for _, b in both], reps, f"{seed}|{f}")
                                          for f in COST_FIELDS}}
    return out

def by_group(ids, feats, fn):
    """Apply fn(questions, group name) to all the questions, then to each group along every breakdown dimension."""
    out = {"overall": fn(ids, "overall"), "by": {}}
    for dim in DIMENSIONS:
        groups = {}
        for q in ids:
            groups.setdefault(feats[q][dim], []).append(q)
        out["by"][dim] = {value: fn(groups[value], f"{dim}={value}") for value in sorted(groups)}
    return out

def failures(rows, feats, ids, judged):
    """Where one arm fails, by cause and by question type, as counts.

    retrieval: a question fails when its whole evidence chain is not in the first k. The cause is its
               outcome: wrong company, wrong year (right company, another filing), missing evidence, or
               an incomplete chain.
    answers:   only with judge labels. A question fails when its answer is not Correct. The cause is the
               retrieval cause, or "evidence_complete" when the whole chain was retrieved and the answer
               is still not correct.
    Incompatible definition and calculation error are causes of an answer failing with its evidence in
    hand. Telling them apart needs a judge that names the cause; the labels carry a verdict, a score and
    a reason only. They are listed as judge-dependent and not counted."""
    def table(cause_of, causes):
        def count(questions):
            found = Counter(c for c in map(cause_of, questions) if c)
            return {"questions": len(questions), "failed": sum(found.values()), "by_cause": {c: found.get(c, 0) for c in causes}}
        types = sorted({feats[q]["question_type"] for q in ids})
        return {**count(ids), "by_question_type": {t: count([q for q in ids if feats[q]["question_type"] == t]) for t in types}}
    retrieval = lambda q: FAILURE_CAUSES.get(rows[q]["outcome"])
    out = {"retrieval": table(retrieval, list(FAILURE_CAUSES.values()))}
    if judged:
        answer = lambda q: None if rows[q]["values"]["answer_correct"] else retrieval(q) or "evidence_complete"
        out["answers"] = table(answer, [*FAILURE_CAUSES.values(), "evidence_complete"])
    else:
        out["answers"] = {"status": "not judged: score with --labels-dir to count answer failures"}
    out["judge_dependent"] = {**{cause: None for cause in JUDGE_DEPENDENT_CAUSES},
                              "status": "judge-dependent: these split the evidence_complete answer failures and need a judge that "
                                        "names the cause; not counted"}
    return out

def score(split, arms, results_dir=RESULTS, frozen_dir=FROZEN, k=10, retrieval_only=False, build=None,
          spread_over=None, pairs=None, require_complete=False, twins_path=TWINS, labels_dir=None,
          bootstrap_reps=BOOTSTRAP_REPS, seed=BOOTSTRAP_SEED):
    """Score `arms` on one split. Returns (result, rows): the summary, and the per-question values
    as rows[arm][question_id].

    build: {arm: {"cost_usd": .., "input_tokens": .., "output_tokens": .., "seconds": ..}}, the totals
           of that arm's graph build. Reported on their own and spread over `spread_over` questions
           (default: the number of questions in the split).
    pairs: [(a, b), ...] to compare. Default: every pair of `arms`, in the order given.
    twins_path: the twin map behind recall_twin and chain_twin. The strict figures never use it.
    bootstrap_reps, seed: the paired bootstrap between arms. 0 reps leaves it out.
    """
    if not arms or len(set(arms)) != len(arms):
        raise ScoreError("name each arm once")
    if k < 1:
        raise ScoreError("k must be at least 1")
    ids, gold, other = load_population(split, frozen_dir)
    feats = {q: features(q, gold[q]) for q in ids}
    twins = load_twins(twins_path)
    kinds = {**RETRIEVAL_METRICS, **TWIN_METRICS, **({} if retrieval_only else CITATION_METRICS)}
    if labels_dir:
        if retrieval_only:
            raise ScoreError("Answer labels cannot be used with retrieval-only scoring")
        kinds.update(ANSWER_METRICS)
    build, spread = build or {}, spread_over or len(ids)
    pairs = [(a, b) for i, a in enumerate(arms) for b in arms[i + 1:]] if pairs is None else pairs
    unknown = sorted(({a for pair in pairs for a in pair} | set(build)) - set(arms))
    if unknown:
        raise ScoreError(f"not among the scored arms: {', '.join(unknown)}")
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    result = {"dataset": DATASET, "split": split, "population": SPLITS[split][1], "questions": len(ids), "k": k,
              "retrieval_only": retrieval_only,
              "ids_sha256": sha(Path(frozen_dir) / SPLITS[split][0]),
              "gold_sha256": sha(Path(frozen_dir) / "gold_passages.json"),
              "twins": {"pairs": len(twins) // 2, "sha256": sha(twins_path)},
              "bootstrap": {"method": "paired percentile bootstrap over questions", "reps": bootstrap_reps, "seed": seed},
              "engine": engine_state(), "arms": {}, "paired": []}
    rows = {}
    for arm in arms:
        path = Path(results_dir) / arm / "answers.jsonl"
        records, ignored = load_answers(path, arm, split, ids, gold, other, retrieval_only)
        missing = len(ids) - len(records)
        if missing and require_complete:
            raise ScoreError(f"{path}: {missing} of {len(ids)} {split} questions have no record")
        rows[arm] = {q: score_question(q, gold[q], records.get(q), k, retrieval_only, twins) for q in ids}
        if labels_dir:
            apply_labels(labels_dir, result, arm, records, rows[arm])
        unknown_fields = sorted(set(build.get(arm, {})) - set(BUILD_FIELDS))
        if unknown_fields:
            raise ScoreError(f"build fields for {arm} must be among {', '.join(BUILD_FIELDS)}; got {', '.join(unknown_fields)}")
        share = {BUILD_FIELDS[f]: v * (1000 if f == "seconds" else 1) / spread for f, v in build.get(arm, {}).items()}
        result["arms"][arm] = {"answers": portable(path), "answers_sha256": sha(path), "run": run_summary(path),
                               "records": len(records), "missing": missing,
                               "ignored_outside_split": ignored, "complete": not missing,
                               **by_group(ids, feats, lambda qs, group: summarize([rows[arm][q] for q in qs], kinds, share)),
                               "failures": failures(rows[arm], feats, ids, bool(labels_dir))}
        if arm in build:
            result["arms"][arm]["build"] = {**build[arm], "spread_over": spread,
                                            "per_question": {f: rnd(v) for f, v in share.items()}}
    for a, b in pairs:
        result["paired"].append({"a": a, "b": b, **by_group(ids, feats, lambda qs, group: compare(
            [rows[a][q] for q in qs], [rows[b][q] for q in qs], kinds, bootstrap_reps, f"{seed}|{a}|{b}|{group}"))})
    return result, {arm: {q: {**feats[q], **rows[arm][q]} for q in ids} for arm in arms}


# ---- text report and command line ----

def render(result):
    k, lines = result["k"], []
    est = lambda m: f"{m['mean']:.3f} " + (f"[{m['ci95'][0]:.3f}, {m['ci95'][1]:.3f}]" if m["ci95"] else "[n/a]")
    pct = lambda m: f"{100 * m['mean']:.1f}%"
    lines.append(f"FinMultiHopQA scores. Split: {result['split']} ({result['population']}), "
                 f"{result['questions']:,} questions, cutoff k={k}"
                 + (", retrieval only (citations not scored)" if result["retrieval_only"] else ""))
    if "judge" in result:
        lines.append(f"Answer judge: {result['judge']['model']} (prompt SHA256 {result['judge']['prompt_sha256']})")
    for arm, r in result["arms"].items():
        lines.append("")
        lines.append(f"{arm}: {r['records']:,} of {result['questions']:,} questions answered"
                     + (f"; {r['missing']:,} MISSING, scored as empty retrievals" if r["missing"] else "")
                     + (f"; {r['ignored_outside_split']:,} records outside the split ignored" if r["ignored_outside_split"] else ""))
        head = [f"Recall@{k}", f"MRR@{k}", f"Whole chain@{k}"]
        columns = ["recall", "mrr", "chain"]
        if "judge" in result:
            head.extend(["Correct", "Partial", "Score / 10"])
            columns.extend(ANSWER_METRICS)
        lines.append(f"  {'':32s}{'n':>6s}  " + "".join(f"{h:24s}" for h in head))
        groups = [("all questions", r["overall"])] + [(f"{dim}={v}", s) for dim in DIMENSIONS for v, s in r["by"][dim].items()]
        for label, s in groups:
            lines.append(f"  {label:32s}{s['n']:6d}  " + "".join(f"{est(s['metrics'][m]):24s}" for m in columns))
        m = r["overall"]["metrics"]
        lines.append(f"  twin-aware, beside the strict figures above: Recall@{k} {est(m['recall_twin'])}, whole chain {est(m['chain_twin'])}")
        doubled = r["by"]["label_status"].get("disney_2023_2024")
        if doubled:
            d = doubled["metrics"]
            lines.append(f"    where the gold is in the Disney filing held twice (n={doubled['n']}): Recall@{k} strict {d['recall']['mean']:.3f}, "
                         f"twin-aware {d['recall_twin']['mean']:.3f}; whole chain strict {d['chain']['mean']:.3f}, twin-aware {d['chain_twin']['mean']:.3f}")
        word = lambda name: WORDING.get(name, name.replace("_", " "))
        lines.append("  outcome per question: complete " + pct(m["chain"]) + "".join(
            f", {word(o)} {pct(m['outcome_' + o])}" for o in OUTCOMES[1:]))
        lines.append("  gold passages missed, by cause: " + ", ".join(f"{word(c)} {pct(m['miss_' + c])}" for c in CAUSES))
        if not result["retrieval_only"]:
            lines.append(f"  citations: recall {est(m['citation_recall'])}, precision {est(m['citation_precision'])}, "
                         f"whole chain {pct(m['citation_chain'])}, cites an unretrieved passage {pct(m['citation_unretrieved'])}")
        f = r["failures"]
        said = {"wrong_year": "wrong year (right company, another filing)", "evidence_complete": "evidence complete"}
        tally = lambda t: f"{t['failed']} of {t['questions']} (" + ", ".join(
            f"{said.get(cause, cause.replace('_', ' '))} {n}" for cause, n in t["by_cause"].items()) + ")"
        lines.append(f"  failures, retrieval (the whole chain is not in the first {k}): {tally(f['retrieval'])}")
        lines += [f"    {kind}: {tally(t)}" for kind, t in f["retrieval"]["by_question_type"].items()]
        if "by_cause" in f["answers"]:
            lines.append(f"  failures, answers (not judged Correct): {tally(f['answers'])}")
            lines += [f"    {kind}: {tally(t)}" for kind, t in f["answers"]["by_question_type"].items()]
        else:
            lines.append("  failures, answers: not judged")
        lines.append("    judge-dependent, not counted: " + ", ".join(c.replace("_", " ") for c in JUDGE_DEPENDENT_CAUSES))
        c = r["overall"].get("cost")
        if c:
            lat = c["latency_ms"]
            lines.append(f"  per question (n={c['n']:,}): ${c['cost_usd']['mean']:.6f}, {c['input_tokens']['mean']:,.0f} tokens in, "
                         f"{c['output_tokens']['mean']:,.0f} out, latency median {lat['median']:,.0f} ms, p95 {lat['p95']:,.0f} ms")
            lines.append(f"  totals: ${c['cost_usd']['total']:.4f}, {c['input_tokens']['total']:,.0f} tokens in, {c['output_tokens']['total']:,.0f} out")
        if "build" in r and c:
            with_build = ", ".join(f"{f} {c[f]['mean_with_build']:,.6g}" for f in COST_FIELDS if "mean_with_build" in c[f])
            lines.append(f"  graph build {json.dumps({f: v for f, v in r['build'].items() if f in BUILD_FIELDS})} "
                         f"spread over {r['build']['spread_over']:,} questions; per question with build: {with_build}")
    for cmp in result["paired"]:
        a, b, o = cmp["a"], cmp["b"], cmp["overall"]
        lines.append("")
        lines.append(f"{a} minus {b}, same {o['n']:,} questions (higher is not always better: see the metric)")
        if result["bootstrap"]["reps"]:
            lines.append(f"  {'':32s}{'difference':>10s} {'95% interval (t)':24s} {'paired bootstrap 95%':24s}")
        items = list(o["metrics"].items()) + [(f, v) for f, v in o.get("cost", {}).items() if f != "n"]
        for name, m in items:
            ci = f"[{m['ci95'][0]:+.4g}, {m['ci95'][1]:+.4g}]" if m["ci95"] else "[n/a]"
            verdict = {"tie": "tie", "a_higher": f"{a} higher", "b_higher": f"{b} higher"}[m["verdict"]]
            p_value = "p<0.0001" if m["p"] < 1e-4 else f"p={m['p']:.4f}"
            boot = m.get("bootstrap_ci95")
            boot = (f"[{boot[0]:+.4g}, {boot[1]:+.4g}]" if boot else "[n/a]") if result["bootstrap"]["reps"] else ""
            lines.append(f"  {name:32s}{m['mean_diff']:+10.4g} {ci:24s} {boot:24s} {p_value:9s} "
                         f"{m['a_higher']:5d} higher {m['tied']:5d} tied {m['b_higher']:5d} lower   {verdict}")
    lines += ["", "Notes",
              f"  Recall@{k}, MRR@{k} and whole chain are strict: scored against the frozen gold passage ids. They are the headline.",
              f"  Twin-aware figures (recall_twin, chain_twin) count a passage for its twin: {result['twins']['pairs']} pairs of passages that "
              f"are the same content of one Disney filing, held under {' and '.join(SAME_FILING)}.",
              "  \"Right company, another filing\" is what the keys outcome_wrong_fiscal_year and miss_wrong_fiscal_year measure. The year is the",
              "  benchmark's file-name label, which is not the fiscal year for every file; label_status groups the questions it affects.",
              f"  Paired bootstrap: {result['bootstrap']['reps']:,} resamples of the questions, seed {result['bootstrap']['seed']}; the same "
              "resamples on every run." if result["bootstrap"]["reps"] else "  Paired bootstrap: off."]
    return "\n".join(lines)

def parse_build(specs):
    """['hybrid:cost_usd=12.5,seconds=840', ...] -> {'hybrid': {'cost_usd': 12.5, 'seconds': 840.0}}"""
    build = {}
    for spec in specs:
        try:
            arm, fields = spec.split(":", 1)
            build[arm] = {key: float(value) for key, value in (item.split("=", 1) for item in fields.split(","))}
        except ValueError:
            raise ScoreError(f"--build takes ARM:cost_usd=1.5,seconds=60 and the like; got {spec!r}")
        if any(not math.isfinite(v) or v < 0 for v in build[arm].values()):
            raise ScoreError(f"--build values must be at least zero; got {spec!r}")
    return build

def main(argv=None):
    ap = argparse.ArgumentParser(description="Score saved FinMultiHopQA runs against the frozen gold passages.")
    ap.add_argument("arms", nargs="+", metavar="ARM", help="arm names: results are read from <results-dir>/<arm>/answers.jsonl")
    ap.add_argument("--split", required=True, choices=list(SPLITS), help="the one population to score; there is no default")
    ap.add_argument("--k", type=int, default=10, help="rank cutoff for recall, MRR and the whole chain (default 10)")
    ap.add_argument("--retrieval-only", action="store_true", help="the run generated no answers: do not score citations")
    ap.add_argument("--require-complete", action="store_true", help="refuse if an arm lacks a record for any question")
    ap.add_argument("--pair", nargs=2, action="append", metavar=("A", "B"), help="compare A minus B (default: every pair)")
    ap.add_argument("--build", action="append", default=[], metavar="ARM:cost_usd=N,seconds=N,input_tokens=N,output_tokens=N",
                    help="totals of an arm's graph build, reported separately and spread across questions")
    ap.add_argument("--spread-over", type=int, help="questions to spread the build over (default: the split's size)")
    ap.add_argument("--twins", type=Path, default=TWINS, help="twin map for the twin-aware figures (default: twins.json beside this file)")
    ap.add_argument("--results-dir", type=Path, default=RESULTS)
    ap.add_argument("--frozen-dir", type=Path, default=FROZEN)
    ap.add_argument("--labels-dir", type=Path, help="judge output directory for answer metrics")
    ap.add_argument("--bootstrap-reps", type=int, default=BOOTSTRAP_REPS, help=f"resamples for the paired bootstrap between arms (default {BOOTSTRAP_REPS}; 0 turns it off)")
    ap.add_argument("--seed", type=int, default=BOOTSTRAP_SEED, help="seed of the paired bootstrap")
    ap.add_argument("--out", type=Path, help="write the full result as JSON")
    ap.add_argument("--per-question", type=Path, help="write per-question values as JSON lines (no gold ids)")
    args = ap.parse_args(argv)
    try:
        if args.spread_over is not None and args.spread_over < 1:
            raise ScoreError("--spread-over must be at least 1")
        if args.bootstrap_reps < 0:
            raise ScoreError("--bootstrap-reps cannot be negative")
        result, rows = score(args.split, args.arms, args.results_dir, args.frozen_dir, args.k, args.retrieval_only,
                             parse_build(args.build), args.spread_over, args.pair and [tuple(p) for p in args.pair],
                             args.require_complete, args.twins, args.labels_dir, args.bootstrap_reps, args.seed)
    except ScoreError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(render(result))
    if args.out:
        args.out.write_text(json.dumps(result, indent=1) + "\n")
    if args.per_question:
        with open(args.per_question, "w") as f:
            for arm in args.arms:
                for q, row in rows[arm].items():
                    f.write(json.dumps({"question_id": q, "arm": arm, "split": args.split, **row}) + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
