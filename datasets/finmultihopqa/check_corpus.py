"""Check the rebuilt FinMultiHopQA corpus against the passage contract and the frozen manifest.

Usage: uv run python datasets/finmultihopqa/check_corpus.py [data/finmultihopqa/test.parquet]

Reads data/finmultihopqa/corpus.jsonl and datasets/finmultihopqa/frozen/*.json. Writes nothing.
- Without the parquet argument: contract, manifest, split and gold checks (standard library only).
- With it (needs pyarrow): also the source checksum, that every passage text is the benchmark's
  chunk_text unchanged, and that the frozen questions are every question the companies cover.
- If data/finmultihopqa/questions.jsonl exists (export_questions.py), it is checked too: question id
  and question text only, for exactly the frozen questions.
Exit status is 0 if every check passes and 1 otherwise.
"""
import hashlib, json, re, sys
from collections import Counter
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parent.parent
frozen = here / "frozen"
corpus_path = root / "data" / "finmultihopqa" / "corpus.jsonl"
questions_path = root / "data" / "finmultihopqa" / "questions.jsonl"
src = Path(sys.argv[1]) if len(sys.argv) > 1 else None

FIELDS = ["passage_id", "dataset", "company", "fiscal_year", "filing_type", "filing_date", "section",
          "text", "source_url"]
NOT_IN_SOURCE = ["filing_date", "section", "source_url"]  # the benchmark gives none of these
ID = re.compile(r"([A-Z.\-]+)_10k_(\d{4})\.pdf\|[^|]+\|[^|]+$")
failures = []

def check(name, bad, expected=None):
    """bad: a list of offending items, or a (got, expected) mismatch when `expected` is given."""
    if expected is not None:
        bad = [] if bad == expected else [f"got {bad!r}, expected {expected!r}"]
    bad = list(bad)
    print(f"{'ok  ' if not bad else 'FAIL'}  {name}")
    if bad:
        failures.append(name)
        for b in bad[:5]:
            print(f"        {b}")
        if len(bad) > 5:
            print(f"        ... {len(bad) - 5} more")

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def load(name):
    return json.loads((frozen / name).read_text())

def group(qid):
    return re.sub(r"-\d+$", "", qid)

for p in [corpus_path] + ([src] if src else []):
    if not p.exists():
        sys.exit(f"missing {p}: download the test split and run `make freeze DATASET=finmultihopqa` (see README.md)")

manifest, companies, gold = load("manifest.json"), load("companies.json"), load("gold_passages.json")
dev, test, retrieval = load("dev_ids.json"), load("test_ids.json"), load("retrieval_ids.json")
# Lines are split on "\n" only: str.splitlines() would also break on U+2028, U+2029, U+0085 and form feed
# inside a text, which the freeze writes unescaped.
passages = [json.loads(line) for line in corpus_path.read_text().split("\n") if line]
ids = [p.get("passage_id") for p in passages]
by_id = {p.get("passage_id"): p for p in passages}

print("Passage contract (contracts/README.md section 1)")
check("every passage has exactly the nine contract fields",
      [p.get("passage_id") for p in passages if sorted(p) != sorted(FIELDS)])
def wrong_types(p):
    s = lambda v: isinstance(v, str) and v != ""
    opt = lambda v: v is None or s(v)
    return not (s(p.get("passage_id")) and s(p.get("company")) and s(p.get("text")) and type(p.get("fiscal_year")) is int
                and opt(p.get("filing_type")) and opt(p.get("filing_date")) and opt(p.get("section"))
                and opt(p.get("source_url")))
check("field types: strings, integer fiscal_year, string or null optionals",
      [p.get("passage_id") for p in passages if wrong_types(p)])
check('dataset is "finmultihopqa" and filing_type is "10-K"',
      [p.get("passage_id") for p in passages if p.get("dataset") != "finmultihopqa" or p.get("filing_type") != "10-K"])
check("fields the benchmark does not give are null: " + ", ".join(NOT_IN_SOURCE),
      [p.get("passage_id") for p in passages if any(p.get(k) is not None for k in NOT_IN_SOURCE)])
def id_disagrees(p):
    m = ID.match(p.get("passage_id") or "")
    return not m or (m.group(1), int(m.group(2))) != (p.get("company"), p.get("fiscal_year"))
check("passage_id is <source_file>|<page_id>|<chunk_id> and agrees with company and fiscal_year",
      [p.get("passage_id") for p in passages if id_disagrees(p)])
check("passage ids are unique and the file is sorted by id",
      [i for i, n in Counter(ids).items() if n > 1] + ([] if ids == sorted(ids) else ["file is not sorted"]))
check("text carries no engine header line",
      [p.get("passage_id") for p in passages if str(p.get("text")).lstrip().startswith("[Company:")])

print("Frozen manifest (datasets/finmultihopqa/frozen/manifest.json)")
check("corpus sha256", sha(corpus_path), manifest["corpus_sha256"])
check("passages", len(passages), manifest["passages"])
check("corpus characters", sum(len(p["text"]) for p in passages), manifest["corpus_chars"])
check("filings", len({(p["company"], p["fiscal_year"]) for p in passages}), manifest["filings"])
check("companies in the corpus, companies.json and the manifest agree",
      [] if sorted({p["company"] for p in passages}) == companies == manifest["companies"] else
      [f"corpus {sorted({p['company'] for p in passages})}", f"companies.json {companies}",
       f"manifest {manifest['companies']}"])
check("question counts: closed, dev, test, retrieval",
      [len(gold), len(dev), len(test), len(retrieval)],
      [manifest["closed_questions"], manifest["dev"], manifest["test"], manifest["retrieval"]])
groups = Counter(group(q) for q in gold)
check("groups and smallest group", [len(groups), min(groups.values())],
      [manifest["groups"], manifest["min_closed_per_group"]])
check("test_ids sha256", sha(frozen / "test_ids.json"), manifest["test_ids_sha256"])

print("Splits")
check("id lists are sorted and free of duplicates",
      [n for n, x in [("dev", dev), ("test", test), ("retrieval", retrieval)] if x != sorted(set(x))])
check("dev and retrieval are disjoint and together are every closed question",
      sorted(set(dev) & set(retrieval)) + sorted((set(dev) | set(retrieval)) ^ set(gold)))
check("test is a subset of retrieval", sorted(set(test) - set(retrieval)))
check("5 dev and 20 test questions in every group",
      [g for g in groups if Counter(map(group, dev))[g] != 5 or Counter(map(group, test))[g] != 20])

print("Gold evidence (datasets/finmultihopqa/frozen/gold_passages.json)")
gold_ids = {i for v in gold.values() for i in v}
check("every question has gold passages", [q for q, v in gold.items() if not v])
check("every gold id resolves to a corpus passage", sorted(gold_ids - set(ids)))
check("every corpus passage is gold evidence for some question", sorted(set(ids) - gold_ids))

questions = [json.loads(line) for line in questions_path.read_text().split("\n") if line] if questions_path.exists() else None
if questions is None:
    print("Question text checks skipped: run `make questions` to export data/finmultihopqa/questions.jsonl.")
else:
    print("Question text (data/finmultihopqa/questions.jsonl)")
    check("every line holds question_id and question, and nothing else",
          [q.get("question_id") for q in questions
           if sorted(q) != ["question", "question_id"] or not all(isinstance(v, str) and v.strip() for v in q.values())])
    asked_ids, frozen_ids = [q.get("question_id") for q in questions], sorted(set(dev) | set(retrieval))
    check("the questions are the frozen slice, each once, sorted by id",
          sorted(set(asked_ids) ^ set(frozen_ids), key=str) + ([] if asked_ids == frozen_ids else ["wrong order or count"]))

if src:
    import pyarrow.parquet as pq
    print(f"Source ({src})")
    check("source sha256", sha(src), manifest["source_sha256"])
    rows = pq.read_table(src, columns=["id", "hops"]).to_pylist()
    check("source rows", len(rows), manifest["source_rows"])
    cid = lambda h: f"{h['source_file']}|{h['page_id']}|{h['chunk_id']}"
    texts, hop_ids, covered = {}, {}, set()
    for r in rows:
        hop_ids[r["id"]] = sorted({cid(h) for h in r["hops"]})
        if {ID.match(i).group(1) for i in hop_ids[r["id"]]} <= set(companies):
            covered.add(r["id"])
        for h in r["hops"]:
            texts.setdefault(cid(h), set()).add(h["chunk_text"])
    check("the benchmark gives one text per passage id", [i for i in ids if len(texts.get(i, ())) != 1])
    check("passage text is the benchmark chunk_text, unchanged",
          [i for i in ids if by_id[i]["text"] not in texts.get(i, ())])
    check("gold ids are the benchmark's hop ids for every question",
          [q for q in gold if gold[q] != hop_ids.get(q)])
    check("the closed questions are every question the eight companies cover", sorted(covered ^ set(gold)))
    if questions is not None:
        asked = pq.read_table(src, columns=["id", "question"])
        asked = dict(zip(asked.column("id").to_pylist(), asked.column("question").to_pylist()))
        check("question text is the benchmark's, unchanged",
              [q.get("question_id") for q in questions if asked.get(q.get("question_id")) != q.get("question")])
else:
    print("Source checks skipped: pass the test split parquet to compare passage text with the benchmark.")

print(f"\n{len(failures)} check(s) failed" if failures else "\nAll checks passed")
sys.exit(1 if failures else 0)
