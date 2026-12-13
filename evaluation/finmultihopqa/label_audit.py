"""Audit of the benchmark's file-name year labels and of the Disney filing that is in the corpus twice.

Usage: uv run python evaluation/finmultihopqa/label_audit.py           # print the counts and check the two files below
       uv run python evaluation/finmultihopqa/label_audit.py --write   # rebuild the two files from the data on disk

Reads   data/finmultihopqa/corpus.jsonl and questions.jsonl (make freeze, make questions)
        datasets/finmultihopqa/frozen/                the question ids and the gold passages
Checks  evaluation/finmultihopqa/twins.json           passage pairs that are one content, used by score.py
or      evaluation/finmultihopqa/question_tags.json   questions whose named year disagrees with their evidence
writes

This is evaluator code: it reads the gold passages, and question_tags.json is derived from them. Nothing
that retrieves or answers may import it or read those two files. It prints counts only, never an id.

What it rests on (established from EDGAR filing records, which are not in this repository; the counts
it prints from the corpus text agree with them):
- For COP, CVX, DUK, GM, NEE, SO and XOM the file named 2022 is the fiscal 2021 10-K. The label is +1.
- DIS_10k_2023.pdf and DIS_10k_2024.pdf are two text extractions of one filing, Disney's fiscal 2024 10-K.
"""
import argparse, hashlib, json, re, sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from score import DATASET, FROZEN, ROOT, SAME_FILING, SHIFTED_2022, TWINS, label_status  # noqa: E402

TAGS = HERE / "question_tags.json"
DATA = ROOT / "data" / DATASET
SPLITS = ["dev", "test", "retrieval", "overall"]
SHIFTED_FILES = {f"{ticker}_10k_2022.pdf" for ticker in SHIFTED_2022}
FIRST, SECOND = SAME_FILING
MIN_TWIN_CHARS = 25   # letters and digits; shorter passages are near-empty and are never twins
NEAR = 0.9            # character similarity, on letters and digits, from which two passages are the same content
TWIN_RULE = (f"Same page and chunk in {FIRST} and {SECOND}; at least {MIN_TWIN_CHARS} letters and digits in each; and, comparing "
             f"letters and digits only, equal text or a difflib ratio of at least {NEAR} on the first 8,000 characters.")
TAG_NAMES = {
    "asks_2022_evidence_fiscal_2021": "The question names 2022 and not 2021, and a gold passage is in a 2022-named file of COP, CVX, "
                                      "DUK, GM, NEE, SO or XOM, whose content is fiscal 2021.",
    "asks_2023_evidence_disney_fiscal_2024": "The question names 2023 and not 2024, and a gold passage is in DIS_10k_2023.pdf, whose "
                                             "content is Disney's fiscal 2024 10-K."}

file_of = lambda passage_id: passage_id.split("|")[0]
squash = lambda text: re.sub(r"[^a-z0-9]", "", text.lower())
years_named = lambda question: {int(y) for y in re.findall(r"\b(20[12]\d)\b", question)}
label_year = lambda passage_id: int(re.search(r"_10k_(\d{4})", passage_id).group(1))
true_year = lambda p: 2021 if file_of(p) in SHIFTED_FILES else 2024 if file_of(p) == FIRST else label_year(p)
kinds_of = lambda q: re.match(r"(qualitative|quantitative)_(\d)hop_(cross_company|cross_year|intra_doc)", q).groups()


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").split("\n") if line.strip()]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---- the two derived files ----

def twin_kind(a, b):
    """"identical", "near" or None for two passage texts, by TWIN_RULE's content test."""
    a, b = squash(a), squash(b)
    if min(len(a), len(b)) < MIN_TWIN_CHARS:
        return None
    if a == b:
        return "identical"
    return "near" if SequenceMatcher(None, a[:8000], b[:8000], autojunk=False).ratio() >= NEAR else None


def build_twins(corpus):
    """[(id in FIRST, id in SECOND, kind)] by TWIN_RULE, from corpus text alone ({passage_id: passage}).
    Only the two files of SAME_FILING are ever paired: the same words in two different filings, such as
    a paragraph a company repeats every year, are two disclosures and stay two passages."""
    pairs = []
    for passage_id in sorted(corpus):
        if file_of(passage_id) == FIRST:
            other = SECOND + "|" + passage_id.split("|", 1)[1]
            kind = twin_kind(corpus[passage_id]["text"], corpus[other]["text"]) if other in corpus else None
            if kind:
                pairs.append((passage_id, other, kind))
    return pairs


def build_tags(question_ids, gold, text):
    """{question_id: [tag]} for the questions TAG_NAMES describes."""
    tags = {}
    for q in question_ids:
        named, files = years_named(text[q]), {file_of(p) for p in gold[q]}
        found = [tag for tag, hit in (
            ("asks_2022_evidence_fiscal_2021", 2022 in named and 2021 not in named and files & SHIFTED_FILES),
            ("asks_2023_evidence_disney_fiscal_2024", 2023 in named and 2024 not in named and FIRST in files)) if hit]
        if found:
            tags[q] = found
    return tags


def twins_file(corpus, corpus_path):
    return {"about": "Passage pairs that are the same content of one filing, extracted twice. Built by label_audit.py from corpus text "
                     "alone. Evaluator only: score.py uses it for the twin-aware figures and for nothing else.",
            "same_filing": [list(SAME_FILING)], "rule": TWIN_RULE, "corpus_sha256": sha256(corpus_path),
            "pairs": [[a, b] for a, b, _ in build_twins(corpus)]}


def tags_file(ids, gold, text, questions_path, frozen):
    return {"about": "Questions whose named year disagrees with the fiscal period of their evidence. Derived from the gold passages by "
                     "label_audit.py. Evaluator only: for showing answer accuracy with and without these questions. Nothing that "
                     "retrieves or answers may read it.",
            "tags": TAG_NAMES, "questions_sha256": sha256(questions_path), "gold_sha256": sha256(Path(frozen) / "gold_passages.json"),
            "questions": dict(sorted(build_tags(ids["overall"], gold, text).items()))}


# ---- the counts ----

def audit(corpus, gold, ids, text):
    """Every count, as {name: value or {split: value}}. `ids` holds dev, test, retrieval and overall."""
    files = lambda q: {file_of(p) for p in gold[q]}
    pairs = build_twins(corpus)
    twin = {**{a: b for a, b, _ in pairs}, **{b: a for a, b, _ in pairs}}
    kind = {**{a: k for a, _, k in pairs}, **{b: k for _, b, k in pairs}}
    per_split = lambda test: {s: sum(1 for q in ids[s] if test(q)) for s in SPLITS}
    out = {"questions": {s: len(ids[s]) for s in SPLITS}}

    first = [p for p in corpus.values() if file_of(p["passage_id"]) == FIRST]
    position = lambda p: p["passage_id"].split("|", 1)[1]
    second_at = {position(p): p for p in corpus.values() if file_of(p["passage_id"]) == SECOND}
    first_text = " ".join(p["text"] for p in first)
    out["disney"] = {
        "passages_in_first": len(first), "passages_in_second": len(second_at),
        "same_position_in_both": sum(position(p) in second_at for p in first),
        "twin_pairs": len(pairs), "identical_pairs": sum(k == "identical" for _, _, k in pairs),
        "near_pairs": sum(k == "near" for _, _, k in pairs),
        "byte_identical_pairs": sum(position(p) in second_at and p["text"] == second_at[position(p)]["text"] for p in first),
        "october_1_2022_mentions": first_text.count("October 1, 2022"),
        "of_which_exhibit_cross_references": len(re.findall(r"for the fiscal year ended October 1, 2022", first_text)),
        "of_which_opening_balances": len(re.findall(r"Balance at October 1, 2022", first_text)),
        "september_28_2024_mentions": first_text.count("September 28, 2024")}

    twin_not_gold = lambda q: [p for p in gold[q] if p in twin and twin[p] not in gold[q]]
    both_gold = lambda q: [p for p in gold[q] if p in twin and twin[p] in gold[q]]
    out["a"] = {
        "gold_in_either_disney_file": per_split(lambda q: files(q) & set(SAME_FILING)),
        "gold_in_both": per_split(lambda q: set(SAME_FILING) <= files(q)),
        "a_gold_passage_has_a_twin": per_split(lambda q: any(p in twin for p in gold[q])),
        "twin_identical": per_split(lambda q: any(kind.get(p) == "identical" for p in gold[q])),
        "twin_near_only": per_split(lambda q: any(p in twin for p in gold[q]) and not any(kind.get(p) == "identical" for p in gold[q])),
        "twin_not_gold": per_split(twin_not_gold),
        "both_twins_gold": per_split(both_gold),
        "max_recall_change_points": {s: round(100 * sum(len(twin_not_gold(q)) / len(gold[q]) for q in ids[s]) / len(ids[s]), 2) for s in SPLITS},
        "max_chain_change_points": {s: round(100 * sum(1 for q in ids[s] if twin_not_gold(q)) / len(ids[s]), 2) for s in SPLITS},
        "share_touching_disney_percent": {s: round(100 * sum(1 for q in ids[s] if files(q) & set(SAME_FILING)) / len(ids[s]), 2) for s in SPLITS}}

    named = lambda q: years_named(text[q])
    shifted = lambda q: bool(files(q) & SHIFTED_FILES)
    out["b"] = {
        "names_2022_gold_in_shifted_file": per_split(lambda q: 2022 in named(q) and shifted(q)),
        "and_not_2021": per_split(lambda q: 2022 in named(q) and 2021 not in named(q) and shifted(q)),
        "names_2023_gold_in_first_disney_file": per_split(lambda q: 2023 in named(q) and FIRST in files(q)),
        "and_not_2024": per_split(lambda q: 2023 in named(q) and 2024 not in named(q) and FIRST in files(q)),
        "gold_in_a_mislabelled_file": per_split(lambda q: shifted(q) or FIRST in files(q)),
        "or_in_the_twin_side": per_split(lambda q: label_status(gold[q]) != "correct"),
        "label_status": {s: dict(sorted(Counter(label_status(gold[q]) for q in ids[s]).items())) for s in SPLITS}}

    mismatch = lambda q, year_of: [p for p in gold[q] if year_of(p) not in named(q)]
    def cause(q):
        found = {"seven_2022" if file_of(p) in SHIFTED_FILES else "disney_2023" if file_of(p) == FIRST else "other"
                 for p in mismatch(q, label_year)}
        return "+".join(sorted(found))
    out["year_mismatch"] = {}
    for s in SPLITS:
        naming = [q for q in ids[s] if named(q)]
        by_label = [q for q in naming if mismatch(q, label_year)]
        out["year_mismatch"][s] = {
            "name_a_year": len(naming), "label_mismatch": len(by_label), "by_cause": dict(sorted(Counter(map(cause, by_label)).items())),
            "gone_with_true_year": sum(1 for q in by_label if not mismatch(q, true_year)),
            "new_with_true_year": sum(1 for q in naming if not mismatch(q, label_year) and mismatch(q, true_year)),
            "mismatch_with_true_year": sum(1 for q in naming if mismatch(q, true_year))}

    mislabelled = SHIFTED_FILES | {FIRST}
    out["c"] = {}
    for s in SPLITS:
        table = {}
        for q in ids[s]:
            question_type, hops, topology = kinds_of(q)
            if topology != "intra_doc":
                row = table.setdefault(f"{topology} {question_type} {hops}-hop", {"total": 0, "one_side": 0, "all_sides": 0})
                row["total"] += 1
                if files(q) & mislabelled:
                    row["all_sides" if files(q) <= mislabelled else "one_side"] += 1
        out["c"][s] = dict(sorted(table.items()))
    topology = lambda q: kinds_of(q)[2]
    out["c_cases"] = {
        "cross_year_spanning_both_disney_files": per_split(lambda q: topology(q) == "cross_year" and set(SAME_FILING) <= files(q)),
        "and_gold_only_in_those_two": per_split(lambda q: topology(q) == "cross_year" and files(q) == set(SAME_FILING)),
        "cross_year_spanning_a_shifted_2022_and_a_2023_file": per_split(
            lambda q: topology(q) == "cross_year" and shifted(q) and any(f.endswith("_2023.pdf") and f != FIRST for f in files(q))),
        "cross_company_with_first_disney_file": per_split(lambda q: topology(q) == "cross_company" and FIRST in files(q)),
        "intra_doc_in_a_mislabelled_file": per_split(lambda q: topology(q) == "intra_doc" and bool(files(q) & mislabelled)),
        "cross_year_with_a_side_mislabelled": per_split(lambda q: topology(q) == "cross_year" and bool(files(q) & mislabelled)),
        "cross_year": per_split(lambda q: topology(q) == "cross_year")}

    groups = {}
    for p in corpus.values():
        groups.setdefault(squash(p["text"]), []).append(file_of(p["passage_id"]))
    repeated = {text: fs for text, fs in groups.items() if len(fs) > 1}
    def group_kind(text, fs):
        if len(text) < MIN_TWIN_CHARS:
            return "near_empty"
        if set(fs) == set(SAME_FILING):
            return "disney_same_filing"
        return "same_file" if len(set(fs)) == 1 else "same_company_other_years" if len({f.split("_")[0] for f in fs}) == 1 else "different_companies"
    out["identical_text_groups"] = dict(sorted(Counter(group_kind(t, fs) for t, fs in repeated.items()).items()))
    out["near_empty_passages_sharing_a_text"] = sum(len(fs) for t, fs in repeated.items() if len(t) < MIN_TWIN_CHARS)
    return out


def load(corpus_path=DATA / "corpus.jsonl", questions_path=DATA / "questions.jsonl", frozen=FROZEN):
    corpus = {p["passage_id"]: p for p in read_jsonl(corpus_path)}
    gold = json.loads((Path(frozen) / "gold_passages.json").read_text())
    ids = {s: json.loads((Path(frozen) / f"{s}_ids.json").read_text()) for s in ("dev", "test", "retrieval")}
    ids["overall"] = sorted(set(ids["dev"]) | set(ids["retrieval"]))
    text = {q["question_id"]: q["question"] for q in read_jsonl(questions_path)}
    return corpus, gold, ids, text


def render(counts):
    row = lambda name, values: f"  {name:68s}" + "".join(f"{values[s]:>10}" for s in SPLITS)
    d, lines = counts["disney"], []
    lines += [f"{FIRST} and {SECOND}: one filing, extracted twice",
              f"  passages in the corpus: {d['passages_in_first']} and {d['passages_in_second']}; same page and chunk in both: {d['same_position_in_both']}",
              f"  twin pairs: {d['twin_pairs']} ({d['identical_pairs']} identical in letters and digits, {d['near_pairs']} near-identical; "
              f"{d['byte_identical_pairs']} byte-identical)",
              f"  in {FIRST}: 'October 1, 2022' appears {d['october_1_2022_mentions']} times, {d['of_which_exhibit_cross_references']} as exhibit "
              f"cross-references and {d['of_which_opening_balances']} as opening balances; 'September 28, 2024' appears {d['september_28_2024_mentions']} times",
              "", f"  {'':68s}" + "".join(f"{s:>10s}" for s in SPLITS), row("questions", counts["questions"]), "", "a. The Disney filing held twice"]
    names = {"gold_in_either_disney_file": "gold in either Disney file", "gold_in_both": "gold in both", "a_gold_passage_has_a_twin": "a gold passage has a twin",
             "twin_identical": "  identical", "twin_near_only": "  near-identical only", "twin_not_gold": "  the twin is not gold (retrieving it scores a miss)",
             "both_twins_gold": "  both twins are gold (the same content needed twice)",
             "max_recall_change_points": "most that twin-awareness can add to Recall@10 (points)",
             "max_chain_change_points": "most that twin-awareness can add to whole chain (points)",
             "share_touching_disney_percent": "share of questions with gold in either Disney file (%)"}
    lines += [row(names[k], v) for k, v in counts["a"].items()]
    lines += ["", "b. Questions and the year label"]
    names = {"names_2022_gold_in_shifted_file": "names 2022, gold in a seven-company 2022 file", "and_not_2021": "  and does not name 2021",
             "names_2023_gold_in_first_disney_file": f"names 2023, gold in {FIRST}", "and_not_2024": "  and does not name 2024",
             "gold_in_a_mislabelled_file": "gold in a mislabelled file (seven 2022 files, first Disney file)", "or_in_the_twin_side": "  or in the twin side"}
    lines += [row(names[k], v) for k, v in counts["b"].items() if k in names]
    for status in ("correct", "seven_2022", "disney_2023_2024", "both"):
        lines.append(row(f"label_status = {status}", {s: counts["b"]["label_status"][s].get(status, 0) for s in SPLITS}))
    lines += ["", "Questions naming a year where a gold passage's label year is not a year the question names"]
    for s in SPLITS:
        m = counts["year_mismatch"][s]
        lines.append(f"  {s:9s}: {m['label_mismatch']} of {m['name_a_year']}, by cause {m['by_cause']}; with the true fiscal year {m['gone_with_true_year']} go, "
                     f"{m['new_with_true_year']} appear, {m['mismatch_with_true_year']} remain")
    lines += ["", "c. Comparisons with gold in a mislabelled file: one side + all sides, of total"]
    for s in SPLITS:
        lines.append(f"  {s}")
        lines += [f"    {name:34s}{r['one_side']:4d} + {r['all_sides']:3d} of {r['total']:4d}" for name, r in counts["c"][s].items()]
    names = {"cross_year_spanning_both_disney_files": "cross_year spanning both Disney files (one filing against itself)",
             "and_gold_only_in_those_two": "  and gold only in those two", "cross_year_spanning_a_shifted_2022_and_a_2023_file":
             "cross_year spanning a seven-company 2022 and a 2023 file (2021 v 2023)", "cross_company_with_first_disney_file": f"cross_company with {FIRST}",
             "intra_doc_in_a_mislabelled_file": "intra_doc in a mislabelled file", "cross_year_with_a_side_mislabelled": "cross_year with a side mislabelled",
             "cross_year": "cross_year, all"}
    lines += [""] + [row(names[k], v) for k, v in counts["c_cases"].items()]
    lines += ["", f"Groups of passages with identical text elsewhere in the corpus: {counts['identical_text_groups']}",
              f"  near-empty passages sharing a text: {counts['near_empty_passages_sharing_a_text']}. Neither these nor a company's repeated paragraphs are twins."]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit year labels and the duplicated Disney filing; build the evaluator's twin map and question tags.")
    ap.add_argument("--write", action="store_true", help="rebuild twins.json and question_tags.json instead of checking them")
    args = ap.parse_args(argv)
    corpus_path, questions_path = DATA / "corpus.jsonl", DATA / "questions.jsonl"
    for path in (corpus_path, questions_path):
        if not path.is_file():
            sys.exit(f"missing {path.relative_to(ROOT)}: run `make freeze` and `make questions` first")
    corpus, gold, ids, text = load(corpus_path, questions_path)
    print(render(audit(corpus, gold, ids, text)))
    wanted = {TWINS: twins_file(corpus, corpus_path), TAGS: tags_file(ids, gold, text, questions_path, FROZEN)}
    stale = []
    for path, content in wanted.items():
        if args.write:
            path.write_text(json.dumps(content, indent=1) + "\n")
            print(f"\nwrote {path.relative_to(ROOT)}")
        elif not path.exists() or json.loads(path.read_text()) != content:
            stale.append(path.relative_to(ROOT).as_posix())
    if stale:
        print(f"\nOUT OF DATE: {', '.join(stale)} do not match the data on disk. Run with --write and review the difference.")
        return 1
    if not args.write:
        print("\ntwins.json and question_tags.json match the data on disk")
    return 0


if __name__ == "__main__":
    sys.exit(main())
