"""SUPPLEMENTARY Fin-RATE real run: the five arms with windowing finrate-bm25-v1, real answers. Spends money.

    CROSSHOLD_ANSWER_TRANSPORT=claude-code uv run python evaluation/finrate/window_run.py \
        --group vectors --max-usd 110
    ... --group graph --store kuzu:.cache/graph/finrate.kuzu --namespace finrate --max-usd 110

Every arm gets the same answer model (claude-sonnet-5-5), prompt, top_k 10, 6,000-token budget and window version.
dev (39) runs before retrieval (747) for each arm. --max-usd is one cap for everything this script spends across
both groups: before each run the spend already recorded in every Fin-RATE window manifest is subtracted from it.
Reruns resume from disk (retry_failed). Graph arms share one process because a Kuzu file takes one writer lock.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import engine.vector  # noqa: E402,F401  before engine.hybrid (import order)
from engine.generation.run import run  # noqa: E402
from engine.hybrid.arms import make_retriever  # noqa: E402
from engine.hybrid.finrate_windows import VERSION  # noqa: E402
from engine.hybrid.runtime import runtime  # noqa: E402
from engine.hybrid.vector_arms import make_vector_retriever  # noqa: E402

MODEL = "claude-sonnet-5-5"
GROUPS = {"vectors": ("vector_filtered", "vector"), "graph": ("hybrid", "hybrid_no_walk", "selfgraph_stock")}
RESULTS = ROOT / "results" / "finrate" / VERSION
# Per-run ceiling as well, about 1.4x the expected list cost, so two group processes cannot both draw the whole rest.
PER_RUN_USD = {"dev": 3.0, "retrieval": 28.0, "test": 12.0}


def spent() -> float:
    """List-price cost of every answer saved by Fin-RATE window runs so far (manifest usage.cost_usd)."""
    total = 0.0
    for manifest in RESULTS.glob("*/*/manifest.json"):
        total += json.loads(manifest.read_text()).get("usage", {}).get("cost_usd", 0.0) or 0.0
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--group", choices=list(GROUPS), required=True)
    ap.add_argument("--store", help="graph store for the graph group, e.g. kuzu:.cache/graph/finrate.kuzu")
    ap.add_argument("--namespace", default="finrate")
    ap.add_argument("--max-usd", type=float, required=True, help="one cap for all Fin-RATE window runs together")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--splits", default="dev,retrieval")
    ap.add_argument("--arms", help="comma-separated subset of the group's arms (default: all of them)")
    args = ap.parse_args()
    if args.group == "graph" and not args.store:
        ap.error("--store is required for the graph group")
    for split in args.splits.split(","):
        for arm in (args.arms.split(",") if args.arms else GROUPS[args.group]):
            if arm not in GROUPS[args.group]:
                ap.error(f"{arm} is not in group {args.group}")
            if arm in GROUPS["vectors"]:
                retrieve = make_vector_retriever(arm, window_version=VERSION)
            else:
                retrieve = make_retriever(arm, store=args.store, namespace=args.namespace, window_version=VERSION)
            left = args.max_usd - spent()
            if left <= 0.5:
                print(f"cap reached: ${spent():.2f} of ${args.max_usd:.2f}; stopping before {arm} {split}", flush=True)
                return 1
            manifest = run(dataset="finrate", split=split, arm=arm, retrieve=retrieve, model=MODEL,
                           allow_api_calls=True, max_usd=min(left, PER_RUN_USD[split]), concurrency=args.concurrency, retry_failed=True,
                           transport="claude-code")
            print(f"SUPPLEMENTARY {arm} {split}: complete={manifest['complete']} counts={manifest['counts']} "
                  f"total spent ${spent():.2f}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        runtime().close()
