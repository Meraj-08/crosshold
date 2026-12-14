"""SUPPLEMENTARY Fin-RATE offline check. No live transport or gold inputs to retrieval."""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.generation.run import run
from engine.hybrid.finrate_windows import VERSION
from engine.hybrid.offline import offline_retrievers
from engine.hybrid.runtime import runtime
from engine.hybrid.vector_arms import offline_vector_retrievers

GRAPH = ROOT / ".cache/graph/finrate-v1-standin.kuzu"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=["all", "vectors", "graph"], default="all")
    options = parser.parse_args()
    arms = {}
    if options.group != "graph":
        arms.update(offline_vector_retrievers("finrate", window_version=VERSION))
    if options.group != "vectors":
        if not GRAPH.is_file():
            parser.error("build the Fin-RATE stand-in graph first")
        report = json.loads((GRAPH.parent / "finrate-v1-report/report.json").read_bytes())
        if (report["dataset"] != "finrate" or report["mode"] != "stand-in"
                or not report["completion"]["extraction_complete"]
                or report["completion"]["passages_complete"] != 1863):
            parser.error("expected the complete supplementary Fin-RATE stand-in graph")
        arms.update(offline_retrievers("kuzu:" + str(GRAPH), "finrate", window_version=VERSION))

    for arm, retrieve in arms.items():
        for split in ("dev", "retrieval"):
            started = time.monotonic()
            manifest = run(dataset="finrate", split=split, arm=arm, retrieve=retrieve,
                           allow_api_calls=False, concurrency=32, retry_failed=True)
            elapsed = time.monotonic() - started
            if not manifest["complete"] or not manifest["stand_in"] or manifest["this_run"]["paid_usd"]:
                raise RuntimeError(f"incomplete {arm} {split}: {manifest['counts']}")
            folder = ROOT / "results/finrate" / VERSION / split / arm
            rows = [json.loads(line) for line in (folder / "answers.jsonl").read_bytes().splitlines()]
            for row in rows:
                mapping = dict(zip(row["passage_ids"], row["window_ids"], strict=True))
                if row["window_version"] != VERSION or row["citation_window_ids"] != [mapping[p] for p in row["citations"]]:
                    raise ValueError("window audit mismatch")
            print(f"SUPPLEMENTARY {arm} {split}: {len(rows)} records, "
                  f"{sum(bool(r['window_ids']) for r in rows)} with context, {elapsed:.2f}s", flush=True)


if __name__ == "__main__":
    try:
        main()
    finally:
        runtime().close()
