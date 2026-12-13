"""Freeze the corpus and question ids BEFORE any model run.

Usage: python datasets/finmultihopqa/freeze_slice.py data/finmultihopqa/test.parquet
Input:  FinMultiHopQA official test split (domyn/FinMultiHopQA, data/test-00000-of-00001.parquet).
Output: datasets/finmultihopqa/frozen/*.json and data/finmultihopqa/corpus.jsonl (contracts/passage.json format)

Rules (fixed here, not tuned on results):
- Companies: greedy pick of K=8 tickers that maximises the number of "closed" questions,
  i.e. questions whose every gold hop comes from a filing of a chosen ticker.
- Groups: the 18 id prefixes (question type x hop count x topology), e.g. qualitative_2hop_cross_company.
- dev  = 5 closed questions per group (tuning only, never reported).
- test = 20 closed questions per group, disjoint from dev (judged answers).
- retrieval = every closed question except dev (passage-recall metrics, no model calls).
- Corpus: every gold passage of every closed question, text unchanged. The engine adds the same
  company and year header for every arm.
Nothing from `answer`, `reasoning_steps`, `nodes`, `pattern` or hop `relationship` enters the corpus.
"""
import hashlib, json, re, sys
from pathlib import Path
import pandas as pd

SEED, K, N_DEV, N_TEST = 20261213, 8, 5, 20
here = Path(__file__).resolve().parent
root = here.parent.parent
src = Path(sys.argv[1])
df = pd.read_parquet(src)

def meta(source_file):
    m = re.match(r"([A-Z.\-]+)_10k_(\d{4})\.pdf$", source_file)
    return m.group(1), int(m.group(2))

def cid(h):
    return f"{h['source_file']}|{h['page_id']}|{h['chunk_id']}"

q_ticks = {r.id: frozenset(meta(h["source_file"])[0] for h in r.hops) for r in df.itertuples()}
counts = {}
for s in q_ticks.values():
    for t in s:
        counts[t] = counts.get(t, 0) + 1
cands = sorted(counts, key=lambda t: (-counts[t], t))[:60]
chosen = set()
for _ in range(K):
    best = max((t for t in cands if t not in chosen),
               key=lambda t: (sum(1 for s in q_ticks.values() if s <= chosen | {t}), t))
    chosen.add(best)

closed = df[df.id.map(lambda i: q_ticks[i] <= chosen)].copy()
closed["group"] = closed.id.str.replace(r"-\d+$", "", regex=True)
closed = closed.sort_values("id")
dev = closed.groupby("group", group_keys=False).sample(N_DEV, random_state=SEED)
rest = closed[~closed.id.isin(dev.id)]
test = rest.groupby("group", group_keys=False).sample(N_TEST, random_state=SEED)

corpus, gold = {}, {}
for r in closed.itertuples():
    gold[r.id] = sorted({cid(h) for h in r.hops})
    for h in r.hops:
        t, fy = meta(h["source_file"])
        corpus[cid(h)] = {"passage_id": cid(h), "dataset": "finmultihopqa", "company": t, "fiscal_year": fy,
                          "filing_type": "10-K", "filing_date": None, "section": None,
                          "text": h["chunk_text"], "source_url": None}

bench = here / "frozen"; bench.mkdir(exist_ok=True)
data = root / "data" / "finmultihopqa"; data.mkdir(parents=True, exist_ok=True)
def dump(name, obj):
    (bench / name).write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
dump("companies.json", sorted(chosen))
dump("dev_ids.json", sorted(dev.id))
dump("test_ids.json", sorted(test.id))
dump("retrieval_ids.json", sorted(rest.id))
dump("gold_passages.json", gold)
with open(data / "corpus.jsonl", "w") as f:
    for k in sorted(corpus):
        f.write(json.dumps(corpus[k], ensure_ascii=False) + "\n")
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
dump("manifest.json", {
    "dataset": "domyn/FinMultiHopQA", "split": "test", "source_sha256": sha(src), "source_rows": len(df),
    "seed": SEED, "companies": sorted(chosen), "closed_questions": len(closed),
    "dev": len(dev), "test": len(test), "retrieval": len(rest), "groups": closed.group.nunique(),
    "min_closed_per_group": int(closed.group.value_counts().min()),
    "passages": len(corpus), "filings": len({(c["company"], c["fiscal_year"]) for c in corpus.values()}),
    "corpus_chars": sum(len(c["text"]) for c in corpus.values()),
    "corpus_sha256": sha(data / "corpus.jsonl"),
    "test_ids_sha256": sha(bench / "test_ids.json"),
})
print((bench / "manifest.json").read_text())
