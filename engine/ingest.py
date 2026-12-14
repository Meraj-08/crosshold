"""make ingest: build what retrieval reads for one dataset, and write a manifest of how it was built.

Usage: uv run python -m engine.ingest --dataset finmultihopqa                        # stand-in model, local graph, no network
       uv run python -m engine.ingest --dataset finmultihopqa --real-api --max-usd N    # real extraction into HydraDB: spends money

Two things are built:
  the graph         by engine.extraction.pilot over every passage of the corpus (this module starts it and adds nothing to it)
  the vector index  by engine.vector:build (local embedding model, no spend), from the corpus under --root. Another
                    entry point can be named in CROSSHOLD_VECTOR_BUILD=module:function (called with the dataset name);
                    "none" skips it. A failed index build is recorded in the manifest, which is written regardless.

Default: the STAND-IN model writing to a local Kuzu graph under .cache/graph/. It makes no model call and its
graph is not the benchmark's graph; the manifest says "stand_in": true. A real ingest needs both --real-api and
--max-usd, the same two switches the extraction pilot needs.

Before anything is built the corpus is checked against the frozen manifest's checksum. Nothing is built from a
corpus the frozen slice does not describe.

Writes results/<dataset>/ingest/<stand-in or model>/manifest.json (engine/manifest.py), beside the pilot's own
report.json: engine commit, the extraction prompt in full with its checksum, the model id, input checksums, frozen id
files, settings, and what the build cost and how long it took as the pilot measured it.
"""
import argparse, importlib, json, os, subprocess, sys, time
from pathlib import Path

from . import manifest as M

ROOT = M.ROOT
DEFAULT_MODEL = "claude-sonnet-5-5"   # the pilot's own default; with the stand-in it only prices the simulated cap
STAND_IN_CAP_USD = 1000.0             # the stand-in spends nothing; the pilot still wants a cap to simulate against


class Refused(Exception):
    """The ingest cannot start as asked. Nothing is built."""


def extraction_prompt():
    """The extraction prompt as engine/extraction defines it, for the manifest. Read, never changed, here."""
    from .extraction import extractor
    return M.prompt_record({"version": extractor.PROMPT_VERSION, "system": extractor.SYSTEM_PROMPT})


DEFAULT_VECTOR_BUILD = "engine.vector:build"


def build_vector_index(dataset, root=ROOT):
    """Kamran's index build, if its entry point has been named. Returns what the manifest records, also when it fails:
    the graph has been built (and maybe paid for) by now, so a failed index must not lose the manifest."""
    spec = os.environ.get("CROSSHOLD_VECTOR_BUILD", DEFAULT_VECTOR_BUILD)
    if spec in ("", "none"):
        return {"status": "not built", "why": "CROSSHOLD_VECTOR_BUILD is set to skip it"}
    module, _, name = spec.partition(":")
    started = time.perf_counter()
    try:
        build = getattr(importlib.import_module(module), name)
        # the default reads the corpus under ingest's root; a named entry point keeps the one-argument call
        result = build(dataset, root=Path(root)) if spec == DEFAULT_VECTOR_BUILD else build(dataset)
    except Exception as error:
        why = f"{type(error).__name__}: {error}".replace(f"{Path(root)}/", "")   # manifests name no absolute path
        return {"status": "failed", "entry_point": spec, "why": why}
    return {"status": "built", "entry_point": spec, "seconds": round(time.perf_counter() - started, 3),
            "result": result if isinstance(result, (dict, list, str, int, float, bool, type(None))) else None}


def ingest(dataset="finmultihopqa", *, root=ROOT, real_api=False, max_usd=None, model=DEFAULT_MODEL, store=None, namespace=None,
           out=None, runner=subprocess.run, log=print):
    """Build the graph (and the vector index when it can be) and write the ingest manifest. Returns the manifest."""
    root = Path(root)
    if real_api and not (max_usd and max_usd > 0):
        raise Refused("a real ingest calls the model for every passage and spends money: it needs REAL_API=1 and MAX_USD")
    if max_usd is not None and not real_api:
        raise Refused("MAX_USD only applies to a real ingest (REAL_API=1); the stand-in spends nothing")
    corpus = root / "data" / dataset / "corpus.jsonl"
    frozen = root / "datasets" / dataset / "frozen" / "manifest.json"
    if not corpus.is_file():
        raise Refused(f"missing {M.portable(corpus, root)}: run `make freeze DATASET={dataset}` first")
    if not frozen.is_file():
        raise Refused(f"missing {M.portable(frozen, root)}: the dataset has no frozen slice to ingest")
    expected = json.loads(frozen.read_text()).get("corpus_sha256")
    if expected != M.sha256(corpus):
        raise Refused(f"{M.portable(corpus, root)} does not match the frozen manifest's corpus_sha256: rebuild it, do not ingest it")

    label = model if real_api else "stand-in"
    out = Path(out) if out else root / "results" / dataset / "ingest" / label
    if not store:
        store = "hydradb" if real_api else f"kuzu:{root / '.cache' / 'graph' / (dataset + '-standin.kuzu')}"
    if store.startswith("kuzu:") and Path(store[5:]).exists():
        raise Refused(f"a graph already exists at {M.portable(store[5:], root)}: ingest builds a new one. Remove it or pass --store")

    command = [sys.executable, "-m", "engine.extraction.pilot", "--dataset", dataset, "--ids", "all", "--corpus", str(corpus),
               "--max-usd", str(max_usd if real_api else STAND_IN_CAP_USD), "--model", model, "--store", store,
               "--out", str(out / "extraction"), "--cache-dir", str(root / ".cache" / "extraction" / dataset),
               "--real-api" if real_api else "--stand-in"]
    if namespace:
        command += ["--namespace", namespace]
    log(f"ingest {dataset}: {'REAL API, cap $%.2f' % max_usd if real_api else 'stand-in model, no network'}; graph in {store.split(':')[0]}")
    started = time.perf_counter()
    done = runner(command, cwd=ROOT, stdout=subprocess.DEVNULL)
    seconds = time.perf_counter() - started
    report_path = out / "extraction" / "report.json"
    report = json.loads(report_path.read_text()) if report_path.is_file() else None
    if report is None:
        raise Refused(f"the extraction pilot left no report (exit {done.returncode}); nothing was recorded")
    usage, completion = report["usage"], report["completion"]

    vector = build_vector_index(dataset, root)
    manifest = M.write(out / "manifest.json", {
        "kind": "ingest", "dataset": dataset, "mode": report["mode"], "stand_in": not real_api, "created_at": M.now(),
        "complete": bool(completion["extraction_complete"]) and done.returncode == 0,
        "engine": M.engine_state(), "environment": M.environment(),
        "frozen": M.frozen_files(root, dataset), "inputs": {"corpus": M.file_record(corpus, root)},
        "prompts": {"extraction": extraction_prompt()},
        "models": {"extraction": report["model"], "priced_as": report["priced_as"]},
        "settings": {"store": store.split(":")[0], "store_path": M.portable(store[5:], root) if store.startswith("kuzu:") else None,
                     "namespace": report["namespace"], "passages": "all", "cap_usd": report["cap_usd"], "splitting": report["splitting"]},
        "graph": {"report": M.file_record(report_path, root), "completion": {k: v for k, v in completion.items() if k != "passages_incomplete"},
                  "passages_incomplete": len(completion["passages_incomplete"]), "stopped_by_cap": report["stopped_by_cap"],
                  "totals": report["graph_namespace_totals"]},
        "vector_index": vector,
        "measured": {"what": "as the extraction pilot recorded it for this build" + ("" if real_api else "; stand-in: simulated, not real usage"),
                     "real_spend_usd": usage["real_spend_usd"], "simulated_cost_usd": usage["simulated_cost_usd"],
                     "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"], "tokens_source": usage["tokens_source"],
                     "model_calls": usage["calls"], "cached_calls": usage["cached_calls"], "model_seconds": usage["model_seconds"],
                     "wall_seconds": round(seconds, 1)}})
    log(f"  graph: {completion['passages_complete']} passages complete, {len(completion['passages_incomplete'])} incomplete"
        f"; vector index: {vector['status']}")
    log(f"  measured: ${usage['real_spend_usd']:.4f} real spend, {usage['calls']} model calls, {seconds:.1f} s"
        + ("" if real_api else f" (stand-in; simulated cost ${usage['simulated_cost_usd']:.2f} is not spend)"))
    log(f"  manifest: {M.portable(out / 'manifest.json', root)}")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the graph (and the vector index when available) for a dataset, with a manifest.")
    ap.add_argument("--dataset", default="finmultihopqa")
    ap.add_argument("--real-api", action="store_true", help="call the real model for extraction. Spends money; needs --max-usd")
    ap.add_argument("--max-usd", type=float, help="hard cap for a real ingest")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="extraction model id")
    ap.add_argument("--store", help="hydradb (real default) or kuzu:<path> (stand-in default: .cache/graph/<dataset>-standin.kuzu)")
    ap.add_argument("--namespace", help="graph namespace, default the dataset")
    ap.add_argument("--root", type=Path, default=ROOT, help="directory holding datasets/, data/ and results/")
    ap.add_argument("--out", type=Path, help="default results/<dataset>/ingest/<stand-in or model>/")
    args = ap.parse_args(argv)
    try:
        manifest = ingest(args.dataset, root=args.root, real_api=args.real_api, max_usd=args.max_usd, model=args.model, store=args.store,
                          namespace=args.namespace, out=args.out)
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0 if manifest["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
