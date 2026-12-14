"""Replay the reported FinMultiHopQA scores from the committed per-question rows. No text, keys, network or model.

Evaluator tooling, standard library only. Reads results/finmultihopqa/rows_v2/ (written by export_rows.py), the
committed run manifests and the committed frozen files (question ids, gold passage ids) and twin map. For every score
file listed in the rows' MANIFEST.json it rebuilds the scorer's inputs in a scratch directory, runs score.score() with
the recorded options, writes the result to --out and, with --check, compares it with the committed file.

Rebuilt inputs:
  <run_arm>/answers.jsonl  one record per row: ids, citations and cost fields. The answer text is not published, so a
                           non-blank answer is replaced by a fixed placeholder and a blank one by "" (the scorer only
                           needs to know whether the answer was blank).
  <run_arm>/manifest.json  the run manifest from manifests_v2.json, written byte for byte as the runner wrote it.
  labels/<run_arm>/<split>.json  the judge's label and 0-10 score per question, with the judge settings.

Provenance. Three fields of a score file describe the ORIGINAL run and cannot be recomputed from the rows:
  engine                  the commit of the code that scored the original run
  arms.*.answers          where the original scorer read the answers file
  arms.*.answers_sha256   checksum of the original raw answers file, which holds the unpublished generated text
The replayed file keeps the original values (recorded in MANIFEST.json, copied, not recomputed) and adds a "replay"
block with what this replay computed for them, the replay's own commit and the checksum of MANIFEST.json. --check
compares everything else exactly, floats included, and skips only that added block.

    python3 evaluation/finmultihopqa/replay_rows.py --check
"""
import argparse, hashlib, json, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score as S  # noqa: E402

ROWS = S.ROOT / "results" / S.DATASET / "rows_v2"
SCORES = S.ROOT / "results" / S.DATASET
PLACEHOLDER = "[answer text not published; this record is replayed from results/finmultihopqa/rows_v2]"
ALLOWED = {"question_id", "arm", "run_arm", "split", "passage_ids", "citations", "answer_blank", "judge_label",
           "judge_score", "input_tokens", "output_tokens", "latency_ms", "cost_usd", "retrieval_latency_ms_fair"}
SKIPPED = ("replay",)
PROVENANCE = ("engine", "arms.*.answers", "arms.*.answers_sha256")


class ReplayError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_rows(rows_dir):
    """The rows' manifest and {(run_arm, split): [rows]}. Refuses a changed file or a field outside ALLOWED."""
    rows_dir = Path(rows_dir)
    manifest = json.loads((rows_dir / "MANIFEST.json").read_text())
    rows = {}
    for name, meta in manifest["files"].items():
        data = (rows_dir / name).read_bytes()
        if sha256(data) != meta["sha256"]:
            raise ReplayError(f"{name}: checksum does not match MANIFEST.json")
        lines = [json.loads(line) for line in data.decode().split("\n") if line.strip()]
        for n, row in enumerate(lines, 1):
            extra = set(row) - ALLOWED
            if extra:
                raise ReplayError(f"{name}:{n}: fields not allowed in published rows: {', '.join(sorted(extra))}")
            if (row["arm"], row["run_arm"], row["split"]) != (meta["arm"], meta["run_arm"], meta["split"]):
                raise ReplayError(f"{name}:{n}: row is for {row['run_arm']}/{row['split']}, file says {meta['run_arm']}/{meta['split']}")
        if len(lines) != meta["rows"]:
            raise ReplayError(f"{name}: {len(lines)} rows, MANIFEST.json says {meta['rows']}")
        rows[(meta["run_arm"], meta["split"])] = lines
    return manifest, rows


def record(row):
    """The answers.jsonl record the scorer reads, rebuilt from one row."""
    r = {"question_id": row["question_id"], "dataset": S.DATASET, "arm": row["run_arm"],
         "passage_ids": row["passage_ids"], "citations": row.get("citations", []),
         **{f: row[f] for f in S.COST_FIELDS}}
    if "answer_blank" in row:
        r["answer"] = "" if row["answer_blank"] else PLACEHOLDER
    return r


def build_inputs(replay, manifest, rows, run_manifests, work, frozen_dir=S.FROZEN):
    """Write the scorer's inputs for one replay into `work`; return (results_dir, labels_dir or None).
    Label files cover exactly the split's questions, as judge.py writes them: a question without a row is
    Incorrect with score 0, and the answers checksum is taken over the records inside the split."""
    results, labels = work / "results", (work / "labels" if replay["labels"] else None)
    ids = S.load_population(replay["split"], frozen_dir)[0] if labels else []
    for run_arm in replay["arms"]:
        lines = rows.get((run_arm, replay["split"]))
        if lines is None:
            raise ReplayError(f"no rows for {run_arm} on {replay['split']}")
        arm_dir = results / run_arm
        arm_dir.mkdir(parents=True, exist_ok=True)
        records = {r["question_id"]: record(r) for r in lines}
        (arm_dir / "answers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records.values()))
        arm = lines[0]["arm"]
        run = run_manifests[replay["run_manifests"]].get(arm)
        if run is not None:
            (arm_dir / "manifest.json").write_text(json.dumps(run, indent=1) + "\n")
        if labels:
            by_q = {r["question_id"]: r for r in lines}
            inside = {q: records[q] for q in ids if q in records}
            label_dir = labels / run_arm
            label_dir.mkdir(parents=True, exist_ok=True)
            (label_dir / f"{replay['split']}.json").write_text(json.dumps({
                "judge": manifest["judge"], "arm": run_arm, "answers_sha256": S.answers_hash(inside),
                "labels": {q: ({"label": by_q[q]["judge_label"], "score": by_q[q]["judge_score"]} if q in by_q
                               else {"label": "Incorrect", "score": 0}) for q in ids}}))
    return results, labels


def replay_one(replay, manifest, rows, run_manifests, frozen_dir=S.FROZEN):
    work = Path(tempfile.mkdtemp(prefix="fmqa-replay-"))
    try:
        results, labels = build_inputs(replay, manifest, rows, run_manifests, work, frozen_dir)
        result, _ = S.score(replay["split"], replay["arms"], results_dir=results, frozen_dir=frozen_dir,
                            k=replay["k"], retrieval_only=replay["retrieval_only"],
                            pairs=[tuple(p) for p in replay["pairs"]], require_complete=replay.get("require_complete", True),
                            labels_dir=labels, bootstrap_reps=replay["bootstrap_reps"], seed=replay["seed"])
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def restore_provenance(result, replay, rows_manifest_sha256):
    """Put the original run's provenance back into a replayed result and record the replay's own values beside it.
    Without recorded provenance (e.g. rows made for tests) the replayed values stay where they are."""
    original = replay.get("provenance")
    computed = {"engine": result["engine"],
                "arms": {arm: {"answers": a["answers"], "answers_sha256": a["answers_sha256"]} for arm, a in result["arms"].items()}}
    if original:
        result["engine"] = original["engine"]
        for arm, values in original["arms"].items():
            result["arms"][arm].update(values)
    result["replay"] = {"replayed_from": "results/finmultihopqa/rows_v2", "rows_manifest_sha256": rows_manifest_sha256,
                        "replay_engine": S.engine_state(), "computed_by_replay": computed,
                        "original_provenance_restored": bool(original), "fields": list(PROVENANCE),
                        "note": "engine, arms.*.answers and arms.*.answers_sha256 describe the original run; they are "
                                "copied from rows_v2/MANIFEST.json and expected to differ from computed_by_replay"}
    return result


def leaf_count(x):
    if isinstance(x, dict):
        return sum(leaf_count(v) for v in x.values())
    if isinstance(x, list):
        return sum(leaf_count(v) for v in x)
    return 1


def skipped(path):
    parts = path.split(".")
    return any(len(p.split(".")) == len(parts) and all(a in ("*", b) for a, b in zip(p.split("."), parts))
               for p in SKIPPED)


def differences(a, b, path=""):
    """Paths where a and b differ, apart from SKIPPED. Exact comparison, floats included."""
    if path and skipped(path):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else k
            if k not in a or k not in b:
                if not skipped(p):
                    out.append(f"{p}: only in {'replay' if k in a else 'committed'}")
            else:
                out += differences(a[k], b[k], p)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: list length {len(a)} vs {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}[{i}]")]
    return [] if a == b and type(a) is type(b) else [f"{path}: {a!r} vs {b!r}"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rows-dir", type=Path, default=ROWS)
    ap.add_argument("--scores-dir", type=Path, default=SCORES, help="where the committed scores_v2_*.json are")
    ap.add_argument("--frozen-dir", type=Path, default=S.FROZEN)
    ap.add_argument("--out", type=Path, help="write the replayed score files here (default: a scratch directory)")
    ap.add_argument("--check", action="store_true", help="compare with the committed score files; exit 1 on any difference")
    a = ap.parse_args(argv)
    try:
        manifest, rows = load_rows(a.rows_dir)
        run_manifests = json.loads((S.ROOT / manifest["run_manifests_file"]).read_text())
        out = a.out or Path(tempfile.mkdtemp(prefix="fmqa-replayed-"))
        out.mkdir(parents=True, exist_ok=True)
        failed = compared = provenance_copied = 0
        manifest_sha = sha256((a.rows_dir / "MANIFEST.json").read_bytes())
        for replay in manifest["replays"]:
            result = restore_provenance(replay_one(replay, manifest, rows, run_manifests, a.frozen_dir), replay, manifest_sha)
            (out / replay["output"]).write_text(json.dumps(result, indent=1) + "\n")
            line = f"{replay['output']}: {replay['split']}, {len(replay['arms'])} arms, {len(replay['pairs'])} pairs"
            if a.check:
                committed = json.loads((a.scores_dir / replay["output"]).read_text())
                diff = differences(result, committed)
                failed += bool(diff)
                copied = 1 + 2 * len(committed["arms"]) if replay.get("provenance") else 0
                compared += leaf_count(committed) - copied
                provenance_copied += copied
                line += f" -> {'MATCH' if not diff else f'{len(diff)} DIFFERENCES'}"
                for d in diff[:20]:
                    line += f"\n    {d}"
            print(line)
        print(f"replayed into {out}")
        if a.check:
            print(f"Original-run provenance ({', '.join(PROVENANCE)}) is restored from rows_v2/MANIFEST.json; "
                  "the values this replay computed for those fields are in each file's \"replay\" block.")
            print(f"ALL METRICS MATCH THE PUBLISHED SCORES: {compared:,} recomputed values in {len(manifest['replays'])} files "
                  f"compared exactly ({provenance_copied} original-run provenance values copied, not recomputed)"
                  if not failed else f"MISMATCH: {failed} of {len(manifest['replays'])} files differ from the published scores")
        return 1 if failed else 0
    except (ReplayError, S.ScoreError, OSError, KeyError, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
