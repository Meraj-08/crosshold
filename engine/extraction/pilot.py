"""Extraction pilot: spine + extraction for a file of passage ids, then a report.

Dry run, stand-in model, no network:
    uv run python -m engine.extraction.pilot --ids IDS --max-usd 1 --stand-in --store memory

Real pilot, only when told to (spends money, writes to HydraDB):
    uv run python -m engine.extraction.pilot --ids IDS --max-usd 5 --real-api --model claude-sonnet-5-5

The run refuses to start without exactly one of --stand-in or --real-api, and stops before the
next estimated reservation exceeds --max-usd (see budget.py). Successful replies are cached under
.cache/extraction/<dataset>/<model>/, so cache hits are free. Unknown charges and in-flight calls can affect actual billing.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from engine.extraction.budget import BudgetedClient, usage_rows
from engine.extraction.extractor import PROMPT_VERSION, PassageExtractor, PieceResult
from engine.extraction.llm import PRICES
from engine.extraction.prepare import (
    MAX_PIECE_CHARS,
    MIN_PROSE_CHARS,
    Piece,
    load_corpus,
    passage_of,
    read_ids,
    split_passage,
)
from engine.extraction.spine import build_spine
from engine.extraction.store import ROOT, is_dryrun_namespace, open_graph
from engine.ontology.schema import SPINE_TYPES

DEFAULT_MODEL = "claude-sonnet-5-5"
EXIT_INCOMPLETE = 3  # reports were written, but extraction_complete is false (cap stop, refusal or failure)

# How each piece status counts toward extraction_complete:
#   extracted  complete: the model replied and its facts were written
#   no_prose   complete: under MIN_PROSE_CHARS of prose, so the rule is no model call (spine only)
#   budget     incomplete: blocked by the cap before its model call; nothing written for it
#   refused    incomplete: the model declined; source text written, no facts
#   failed     incomplete: the call errored or was cut off; source text written, no facts
COMPLETE_STATUSES = ("extracted", "no_prose")
INCOMPLETE_STATUSES = ("budget", "refused", "failed")
FORBIDDEN_INPUTS = {"gold_passages.json", "dev_ids.json", "retrieval_ids.json", "test_ids.json"}


def build_client(args):
    cache_dir = Path(args.cache_dir) if args.cache_dir else ROOT / ".cache" / "extraction" / args.dataset
    if args.real_api:
        from engine.extraction import claude_code
        from engine.extraction.llm import CachedAnthropic

        # CROSSHOLD_LLM_TRANSPORT=claude-code applies here, to extraction, and nowhere else.
        client = CachedAnthropic(
            args.model, cache_dir / args.model, effort=args.effort, max_tokens=args.max_tokens,
            concurrency=args.concurrency, client=claude_code.ClaudeCodeClient() if claude_code.selected() else None,
        )
        return BudgetedClient(client, args.max_usd)
    from engine.extraction.standin import STAND_IN_MODEL, stand_in_client

    client = stand_in_client(
        cache_dir / STAND_IN_MODEL, effort=args.effort, max_tokens=args.max_tokens, concurrency=args.concurrency
    )
    return BudgetedClient(client, args.max_usd, price_as=args.model)


def piece_metadata(piece: Piece, dataset: str) -> dict:
    return {
        "dataset": dataset,
        "passage_id": piece.passage_id,
        "piece": piece.piece,
        "pieces": piece.pieces,
        "company": piece.company,
        "fiscal_year": piece.fiscal_year,
        "filing_type": piece.filing_type,
        "start": piece.start,
        "end": piece.end,
    }


async def run(args) -> dict:
    corpus = load_corpus(args.corpus)
    ids = sorted(corpus) if args.ids == "all" else read_ids(args.ids)
    missing = [i for i in ids if i not in corpus]
    if missing:
        raise SystemExit(f"{len(missing)} ids are not in {args.corpus}, e.g. {missing[:3]}")
    passages = [corpus[i] for i in ids]
    pieces = [p for row in passages for p in split_passage(row)]

    budget = build_client(args)
    extractor = PassageExtractor(budget)
    timings: dict[str, float] = {}

    async with open_graph(args.store, args.dataset, args.namespace) as graph:
        t = time.monotonic()
        spine = build_spine(passages, args.dataset)
        await graph.insert.facts(spine)
        timings["spine_seconds"] = time.monotonic() - t

        t = time.monotonic()
        gate = asyncio.Semaphore(args.concurrency)

        async def one(piece: Piece) -> PieceResult:
            async with gate:
                if budget.stopped and piece.needs_extraction:
                    return PieceResult(piece.piece_id, piece.passage_id, "budget", error="not started: cap reached")
                return await extractor.extract_piece(piece)

        results = await asyncio.gather(*(one(p) for p in pieces))
        timings["extraction_seconds"] = time.monotonic() - t

        t = time.monotonic()
        write_warnings: Counter = Counter()
        for piece, res in zip(pieces, results):
            if res.status == "budget":
                continue
            out = await graph.insert.text(
                piece.indexed_text,
                source_id=piece.piece_id,
                metadata=piece_metadata(piece, args.dataset),
                facts=res.facts,
            )
            write_warnings.update(w.code for w in out.warnings)
        timings["write_seconds"] = time.monotonic() - t
        exported = await graph.export_facts()

    return build_report(args, corpus, ids, pieces, results, spine, exported, budget, timings, write_warnings)


# --- report -------------------------------------------------------------------------------


def _evidence_paths(exported: dict, corpus: dict, limit: int) -> list[dict]:
    """Cross-company and cross-year paths through extracted concepts, with their evidence."""
    ents = {e["id"]: e for e in exported["entities"]}
    name = lambda i: ents[i]["name"] if i in ents else i  # noqa: E731
    by_concept: dict[str, list[dict]] = defaultdict(list)
    for r in exported["relations"]:
        src = ents.get(r["from_entity"], {})
        if src.get("type") == "Company" and r["type"] not in ("FILED", "IN_SECTOR"):
            by_concept[r["to_entity"]].append(r)

    def hop(r: dict) -> dict:
        ev = next((e for e in r.get("evidence", []) if e.get("quote")), (r.get("evidence") or [{}])[0])
        sid = ev.get("source_id")
        return {
            "from": name(r["from_entity"]),
            "relation": r["type"],
            "to": name(r["to_entity"]),
            "passage_id": passage_of(sid) if sid else None,
            "quote": ev.get("quote"),
        }

    paths = []
    for concept, rels in sorted(by_concept.items(), key=lambda kv: -len({r["from_entity"] for r in kv[1]})):
        companies = {}
        for r in rels:
            companies.setdefault(r["from_entity"], r)
        if len(companies) >= 2:
            a, b = list(companies.values())[:2]
            paths.append({"kind": "cross-company", "via": name(concept), "hops": [hop(a), hop(b)]})
        if len(paths) >= limit:
            break
    for r in exported["relations"]:
        if len(paths) >= 2 * limit:
            break
        sids = [e.get("source_id") for e in r.get("evidence", []) if e.get("source_id")]
        years = {}
        for sid in sids:
            fy = corpus.get(passage_of(sid), {}).get("fiscal_year")
            years.setdefault(fy, sid)
        if r["type"] not in ("MENTIONS",) and len([y for y in years if y]) >= 2:
            h = hop(r)
            paths.append(
                {"kind": "cross-year", "via": h["to"], "hops": [h], "passage_ids": sorted({passage_of(s) for s in sids})}
            )
    return paths


def build_report(args, corpus, ids, pieces, results, spine, exported, budget, timings, write_warnings) -> dict:
    status = Counter(r.status for r in results)
    stopped_passages = {r.passage_id for r in results if r.status == "budget"}
    attempted = [i for i in ids if i not in stopped_passages]  # every piece got its model call or needed none
    incomplete_passages = sorted({r.passage_id for r in results if r.status in INCOMPLETE_STATUSES})
    extracted_passages = {r.passage_id for r in results if r.status == "extracted"}
    completion = {
        "extraction_complete": not incomplete_passages,
        "pieces_total": len(results),
        **{f"pieces_{s}": status.get(s, 0) for s in (*COMPLETE_STATUSES, *INCOMPLETE_STATUSES)},
        "passages_complete": len(ids) - len(incomplete_passages),
        "passages_incomplete": incomplete_passages,
        "rule": "complete = every piece is extracted or no_prose; budget, refused and failed pieces make it incomplete",
    }
    stats = Counter()
    for r in results:
        stats.update(r.stats)

    ents = exported["entities"]
    rels = exported["relations"]
    node_types = Counter(e["type"] for e in ents)
    edge_types = Counter(r["type"] for r in rels)

    rows = usage_rows(budget.inner.usage_log, budget.log_offset)
    calls = len(rows)
    paid = [r for r in rows if not r["cached"]]
    tok_in = sum(r["input_tokens"] for r in rows)
    tok_out = sum(r["output_tokens"] for r in rows)
    model_seconds = sum(r["seconds"] for r in paid)
    n = max(len(attempted), 1)
    simulated = not args.real_api
    cost_all = budget.cost(tok_in, tok_out)
    paid_cost = budget.cost(sum(r["input_tokens"] for r in paid), sum(r["output_tokens"] for r in paid))

    # Projection to the whole corpus, scaled by extraction-input characters (what drives tokens).
    all_pieces = [p for row in corpus.values() for p in split_passage(row)]
    full_chars = sum(len(p.extraction_input) for p in all_pieces if p.needs_extraction)
    full_calls = sum(1 for p in all_pieces if p.needs_extraction)
    done = {r.piece_id for r in results if r.status in ("extracted", "refused", "failed")}
    sample_chars = sum(len(p.extraction_input) for p in pieces if p.piece_id in done)
    scale = full_chars / sample_chars if sample_chars else 0.0
    wall = sum(timings.values())
    projection = {
        "kind": "estimate",
        "basis": (
            "token counts of this run scaled by extraction-input characters; "
            + ("stand-in tokens (characters / 4), not real model usage" if simulated else "real usage log")
        ),
        "passages": len(corpus),
        "model_calls": full_calls,
        "scale_by_characters": round(scale, 2),
        "input_tokens": round(tok_in * scale),
        "output_tokens": round(tok_out * scale),
        "seconds_sequential_model_time": round(model_seconds * scale, 1),
        "cost_usd_by_model": {
            m: round((tok_in * scale * p_in + tok_out * scale * p_out) / 1e6, 2) for m, (p_in, p_out) in PRICES.items()
        },
        "cost_usd_by_passage_count": round(cost_all * len(corpus) / n, 2),
    }

    report = {
        "mode": "real-api" if args.real_api else "stand-in",
        "transport": budget.inner.transport if args.real_api else "stand-in",
        "model": budget.inner.model,
        "priced_as": budget.price_model,
        "prompt_version": PROMPT_VERSION,
        "dataset": args.dataset,
        "store": args.store,
        "namespace": args.namespace or args.dataset,
        "ids_file": str(args.ids),
        "cap_usd": budget.cap,
        "stopped_by_cap": budget.stopped,
        "splitting": {"max_piece_effective_chars": MAX_PIECE_CHARS, "min_prose_chars": MIN_PROSE_CHARS},
        "completion": completion,
        "passages": {
            "requested": len(ids),
            "attempted": len(attempted),
            "with_extracted_facts": len(extracted_passages),
            "pieces": len(pieces),
            "split_passages": sum(1 for i in ids if split_passage(corpus[i])[0].pieces > 1),
        },
        "pieces_by_status": dict(status),
        "this_run": {
            "spine_entities": len(spine["entities"]),
            "spine_relations": len(spine["relations"]),
            "extracted": {k: stats[k] for k in sorted(stats)},
        },
        "graph_namespace_totals": {
            "nodes_by_type": dict(sorted(node_types.items())),
            "edges_by_type": dict(sorted(edge_types.items())),
            "concept_nodes": sum(v for k, v in node_types.items() if k not in SPINE_TYPES),
        },
        "write_warnings": dict(write_warnings),
        "failures": [
            {"piece_id": r.piece_id, "status": r.status, "error": r.error}
            for r in results
            if r.status in ("refused", "failed", "budget")
        ],
        "usage": {
            "calls": calls,
            "cached_calls": calls - len(paid),
            "real_calls": 0 if simulated else len(paid),
            "real_spend_usd": 0.0 if simulated else round(paid_cost, 4),
            "simulated_calls": len(paid) if simulated else 0,
            "simulated_cost_usd": round(paid_cost, 4) if simulated else 0.0,
            "input_tokens": tok_in,
            "output_tokens": tok_out,
            "tokens_source": "stand-in estimate (characters / 4)" if simulated else "model usage",
            "list_price_usd_all_calls": round(cost_all, 4),
            "model_seconds": round(model_seconds, 1),
            **{k: round(v, 2) for k, v in timings.items()},
            "per_passage": {
                "input_tokens": round(tok_in / n),
                "output_tokens": round(tok_out / n),
                "cost_usd": round(cost_all / n, 5),
                "wall_seconds": round(wall / n, 3),
                "model_seconds": round(model_seconds / n, 3),
            },
        },
        "projection_full_corpus": projection,
        "evidence_paths": _evidence_paths(exported, corpus, args.paths),
    }
    return report


def render_markdown(rep: dict) -> str:
    u, p, pr, c = rep["usage"], rep["passages"], rep["projection_full_corpus"], rep["completion"]
    lines = [
        f"# Extraction pilot: {rep['dataset']}, {rep['mode']}"
        + (f" via {rep['transport']}" if rep.get("transport") not in (None, "api", "stand-in") else ""),
        "",
        f"Model `{rep['model']}` (priced as `{rep['priced_as']}`), prompt `{rep['prompt_version']}`, "
        f"store `{rep['store']}`, cap ${rep['cap_usd']:.2f}"
        + (" — **budget guard stopped new requests**" if rep["stopped_by_cap"] else ""),
        "",
        ("**Extraction complete.**" if rep["completion"]["extraction_complete"] else
         f"**Extraction INCOMPLETE**: {len(rep['completion']['passages_incomplete'])} passages have blocked, "
         "refused or failed pieces (see Completion)."),
    ]
    if rep["mode"] == "stand-in":
        lines += ["", "**Stand-in model.** Facts come from keyword rules and token counts are characters / 4. "
                  "This run checks the pipeline, not extraction quality or real cost."]
    lines += [
        "",
        "## Completion",
        "",
        f"- {c['rule']}",
        f"- pieces {c['pieces_total']}: extracted {c['pieces_extracted']}, no_prose {c['pieces_no_prose']}, "
        f"blocked by cap {c['pieces_budget']}, refused {c['pieces_refused']}, failed {c['pieces_failed']}",
        f"- passages complete {c['passages_complete']}, incomplete {len(c['passages_incomplete'])}",
        "",
        "## Passages",
        "",
        f"- requested {p['requested']}, attempted {p['attempted']} (no piece blocked by the cap), "
        f"with extracted facts {p['with_extracted_facts']}",
        f"- pieces {p['pieces']} ({p['split_passages']} passages split); by status: {rep['pieces_by_status']}",
        "",
        "## Graph (namespace totals)",
        "",
        "| Node type | Count |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in rep["graph_namespace_totals"]["nodes_by_type"].items()],
        "",
        "| Edge type | Count |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in rep["graph_namespace_totals"]["edges_by_type"].items()],
        "",
        f"Extraction checks this run: {rep['this_run']['extracted']}",
        f"Write warnings: {rep['write_warnings'] or 'none'}",
        "",
        "## Evidence paths",
        "",
    ]
    for path in rep["evidence_paths"]:
        lines.append(f"- **{path['kind']}** via *{path['via']}*")
        for h in path["hops"]:
            q = f' — "{h["quote"]}"' if h.get("quote") else ""
            lines.append(f"  - {h['from']} -[{h['relation']}]-> {h['to']} (`{h['passage_id']}`){q}")
        if path.get("passage_ids"):
            lines.append(f"  - evidence passages: {', '.join(f'`{x}`' for x in path['passage_ids'])}")
    if not rep["evidence_paths"]:
        lines.append("none found")
    lines += ["", "## Failures and refusals", ""]
    lines += [f"- `{f['piece_id']}` {f['status']}: {f['error']}" for f in rep["failures"]] or ["none"]
    lines += [
        "",
        "## Usage",
        "",
        f"- **estimated real spend ${u['real_spend_usd']:.4f}** ({u['real_calls']} real model calls with recorded usage)",
        "- Unknown charges are excluded. Check provider billing before rerunning after a transport failure.",
        f"- simulated: {u['simulated_calls']} stand-in calls, ${u['simulated_cost_usd']:.4f} at `{rep['priced_as']}` "
        "prices (not spent)" if u["simulated_calls"] else "- simulated: none",
        f"- calls {u['calls']} ({u['cached_calls']} cached replays); tokens in {u['input_tokens']:,}, "
        f"out {u['output_tokens']:,} ({u['tokens_source']})",
        f"- list price of all calls incl. cached replays ${u['list_price_usd_all_calls']:.4f}",
        f"- seconds: spine {u.get('spine_seconds')}, extraction {u.get('extraction_seconds')}, "
        f"writes {u.get('write_seconds')}, model time {u['model_seconds']}",
        f"- per passage: {u['per_passage']}",
        "",
        f"## Projection to all {pr['passages']} passages (ESTIMATE, not measured)",
        "",
        f"Basis: {pr['basis']}.",
        f"Scaled by extraction-input characters (x{pr['scale_by_characters']}); {pr['model_calls']} model calls.",
        f"Input tokens {pr['input_tokens']:,}, output tokens {pr['output_tokens']:,}, "
        f"sequential model time {pr['seconds_sequential_model_time']} s.",
        "",
        "| Model | Projected USD |",
        "| --- | --- |",
        *[f"| {m} | {c} |" for m, c in pr["cost_usd_by_model"].items()],
        "",
        f"By passage count instead: ${pr['cost_usd_by_passage_count']} at `{rep['priced_as']}` prices.",
    ]
    return "\n".join(lines) + "\n"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", required=True, help="passage ids: JSON list, {'passage_ids': [...]}, one per line, or 'all'")
    ap.add_argument("--max-usd", type=float, required=True, help="local estimated spending limit for this run")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--real-api", action="store_true", help="call the real model API (spends money)")
    mode.add_argument("--stand-in", action="store_true", help="use the offline stand-in model")
    ap.add_argument("--dataset", default="finmultihopqa")
    ap.add_argument("--corpus", help="default data/<dataset>/corpus.jsonl")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="model id; with --stand-in, the price used for the cap")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--max-tokens", type=int, default=6000, help="output token limit reserved per call")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--store", help="hydradb (real default), memory (stand-in default), or kuzu:<path>")
    ap.add_argument("--namespace", help="graph namespace, default the dataset; dryrun-* for throwaway runs")
    ap.add_argument("--cache-dir", help="default .cache/extraction/<dataset>")
    ap.add_argument("--out", help="report directory, default results/<dataset>/pilot/<model>")
    ap.add_argument("--paths", type=int, default=5, help="evidence paths to show per kind")
    args = ap.parse_args(argv)
    if not math.isfinite(args.max_usd) or args.max_usd < 0:
        ap.error("--max-usd must be finite and nonnegative")
    if args.max_tokens <= 0 or args.concurrency <= 0:
        ap.error("--max-tokens and --concurrency must be positive")
    if not (args.real_api or args.stand_in):
        ap.error("pass --stand-in for a dry run, or --real-api to call the model (spends money)")
    if args.store is None:
        args.store = "memory" if args.stand_in else "hydradb"
    if args.stand_in and args.store == "hydradb" and not is_dryrun_namespace(args.namespace):
        ap.error("stand-in HydraDB runs require a separate --namespace dryrun-<name>")
    if Path(args.ids).name in FORBIDDEN_INPUTS:
        ap.error(f"{args.ids} holds question ids or gold evidence; extraction takes passage ids only")
    if args.model not in PRICES:
        ap.error(f"--model must have a list price in engine/extraction/llm.py: {', '.join(PRICES)}")
    args.corpus = args.corpus or str(ROOT / "data" / args.dataset / "corpus.jsonl")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    rep = asyncio.run(run(args))
    label = args.model if args.real_api else f"stand-in-as-{args.model}"
    out = Path(args.out) if args.out else ROOT / "results" / args.dataset / "pilot" / label
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1) + "\n")
    md = render_markdown(rep)
    (out / "report.md").write_text(md)
    print(md)
    print(f"report: {out / 'report.md'}")
    if not rep["completion"]["extraction_complete"]:
        print(
            f"extraction incomplete: {len(rep['completion']['passages_incomplete'])} passages "
            f"(stopped_by_cap={rep['stopped_by_cap']}); exit {EXIT_INCOMPLETE}",
            file=sys.stderr,
        )
        return EXIT_INCOMPLETE
    return 0


if __name__ == "__main__":
    sys.exit(main())
