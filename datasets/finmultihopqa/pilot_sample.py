"""Select the extraction pilot from corpus.jsonl alone. Run after make freeze."""
import json
import random
import re
from collections import Counter
from pathlib import Path
from statistics import quantiles

DATA = Path(__file__).resolve().parents[2] / "data" / "finmultihopqa"
SEED = 20261213
SIZE = 50
# Markdown separator row, allowing alignment markers and optional outer pipes.
TABLE = re.compile(r"^[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)+\|?[ \t]*$", re.M)


def select(passages):
    eligible = {p["passage_id"]: p for p in passages if len(p["text"].strip()) >= 25}
    if len(eligible) < SIZE:
        raise ValueError(f"Need {SIZE} distinct eligible passages")
    low, high = quantiles((len(p["text"].strip()) for p in eligible.values()), n=3)
    groups = {}
    for pid, passage in eligible.items():
        text = passage["text"].strip()
        length = "short" if len(text) <= low else "long" if len(text) > high else "median"
        groups[pid] = {
            "filing": f"{passage['company']}-{passage['fiscal_year']}",
            "company": passage["company"],
            "year": passage["fiscal_year"],
            "length": length,
            "table": "with" if TABLE.search(text) else "without",
        }

    remaining = sorted(groups)
    random.Random(SEED).shuffle(remaining)
    counts = {key: Counter() for key in groups[remaining[0]]}

    def priority(pid):
        # Prefer underrepresented filings first. Seeded order breaks ties.
        return tuple(counts[key][value] for key, value in groups[pid].items())

    chosen = []
    for _ in range(SIZE):
        pid = min(remaining, key=priority)
        remaining.remove(pid)
        chosen.append(pid)
        for key, value in groups[pid].items():
            counts[key][value] += 1
    return {
        "seed": SEED,
        "eligible": len(eligible),
        "length_tertiles_chars": [low, high],
        "distribution": counts,
        "passage_ids": chosen,
    }


if __name__ == "__main__":
    with (DATA / "corpus.jsonl").open() as corpus:
        sample = select(json.loads(line) for line in corpus)
    output = DATA / "pilot_sample.json"
    output.write_text(json.dumps(sample, indent=2, sort_keys=True) + "\n")
    print(output)
    print(json.dumps(sample["distribution"], sort_keys=True))
