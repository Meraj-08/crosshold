"""Tests of replay_rows.py on the scorer's synthetic fixtures: scoring the rows must give what scoring the
answers gave, the rows may hold no text, and the comparison skips only the named provenance fields."""
import copy, hashlib, json, shutil, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay_rows as R  # noqa: E402
import score as S  # noqa: E402

FROZEN, RESULTS = HERE / "fixtures" / "frozen", HERE / "fixtures" / "results"
ARMS = ["alpha", "beta"]
LABELS = {"Correct": 10, "Partial": 5, "Incorrect": 0}
JUDGE = {"model": "synthetic", "prompt_sha256": "0" * 64, "seed": 1, "source_sha256": "1" * 64, "split": "test"}


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().split("\n") if line.strip()]


def judged(record):
    """A fixed synthetic verdict per question, the same on both sides of a comparison."""
    if not record.get("answer", "").strip():
        return "Incorrect"
    return list(LABELS)[int(hashlib.sha256(record["question_id"].encode()).hexdigest(), 16) % 3]


class Replay(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def rows_dir(self, splits=("retrieval", "test"), labels=False, extra=None):
        """Rows and MANIFEST.json for the fixture arms, built the way export_rows.py builds them."""
        out = self.tmp / "rows"
        out.mkdir(exist_ok=True)
        files, replays = {}, []
        for split in splits:
            for arm in ARMS:
                lines = []
                # Every record of the run, as export_rows.py does: the scorer counts records outside the split.
                for r in read_jsonl(RESULTS / arm / "answers.jsonl"):
                    row = {"question_id": r["question_id"], "arm": arm, "run_arm": arm, "split": split,
                           "passage_ids": r["passage_ids"]}
                    if split == "test":
                        row.update(citations=r["citations"], answer_blank=not r["answer"].strip(),
                                   judge_label=judged(r), judge_score=LABELS[judged(r)])
                    row.update({f: r[f] for f in S.COST_FIELDS}, **(extra or {}))
                    lines.append(json.dumps(row))
                data = ("\n".join(lines) + "\n").encode()
                name = f"{arm}_{split}.jsonl"
                (out / name).write_bytes(data)
                files[name] = {"arm": arm, "run_arm": arm, "split": split, "rows": len(lines),
                               "sha256": hashlib.sha256(data).hexdigest()}
            replays.append({"output": f"{split}.json", "split": split, "retrieval_only": split == "retrieval",
                            "labels": labels and split == "test", "arms": ARMS, "pairs": [["alpha", "beta"]], "k": 10,
                            "bootstrap_reps": 200, "seed": 7, "require_complete": False, "run_manifests": "none"})
        (out / "MANIFEST.json").write_text(json.dumps({"judge": JUDGE, "files": files, "replays": replays}))
        return out

    def labels_dir(self):
        """Judge label files for the raw fixture answers, as judge.py writes them."""
        out = self.tmp / "labels"
        ids = json.loads((FROZEN / "test_ids.json").read_text())
        for arm in ARMS:
            records = {r["question_id"]: r for r in read_jsonl(RESULTS / arm / "answers.jsonl") if r["question_id"] in ids}
            labels = {q: {"label": judged(records[q]), "score": LABELS[judged(records[q])]} if q in records
                      else {"label": "Incorrect", "score": 0} for q in ids}
            (out / arm).mkdir(parents=True)
            (out / arm / "test.json").write_text(json.dumps({"judge": JUDGE, "arm": arm,
                                                             "answers_sha256": S.answers_hash(records), "labels": labels}))
        return out

    def direct(self, replay, labels=None):
        result, _ = S.score(replay["split"], replay["arms"], results_dir=RESULTS, frozen_dir=FROZEN, k=replay["k"],
                            retrieval_only=replay["retrieval_only"], pairs=[tuple(p) for p in replay["pairs"]],
                            labels_dir=labels, bootstrap_reps=replay["bootstrap_reps"], seed=replay["seed"])
        return result

    def replayed(self, rows_dir, i):
        manifest, rows = R.load_rows(rows_dir)
        replay = manifest["replays"][i]
        return replay, R.replay_one(replay, manifest, rows, {"none": {}}, FROZEN)

    def with_provenance(self, replay, direct):
        """Record the original run's provenance in the replay spec, as export_rows.py does from a committed file."""
        replay["provenance"] = {"engine": direct["engine"],
                                "arms": {a: {"answers": v["answers"], "answers_sha256": v["answers_sha256"]}
                                         for a, v in direct["arms"].items()}}
        return replay

    def check_round_trip(self, rows_dir, i, labels=None):
        replay, result = self.replayed(rows_dir, i)
        direct = self.direct(replay, labels)
        R.restore_provenance(result, self.with_provenance(replay, direct), "x" * 64)
        self.assertEqual(R.differences(result, direct), [])
        return result, direct

    def test_retrieval_split_replays_exactly(self):
        self.check_round_trip(self.rows_dir(), 0)

    def test_test_split_with_citations_replays_exactly(self):
        self.check_round_trip(self.rows_dir(), 1)

    def test_judged_scores_replay_exactly(self):
        result, direct = self.check_round_trip(self.rows_dir(splits=("test",), labels=True), 0, self.labels_dir())
        self.assertIn("answer_score", direct["arms"]["alpha"]["overall"]["metrics"])

    def test_replay_block_records_what_the_replay_computed(self):
        result, direct = self.check_round_trip(self.rows_dir(), 0)
        block = result["replay"]
        self.assertTrue(block["original_provenance_restored"])
        self.assertEqual(block["fields"], list(R.PROVENANCE))
        self.assertEqual(result["arms"]["alpha"]["answers"], direct["arms"]["alpha"]["answers"])
        self.assertNotEqual(block["computed_by_replay"]["arms"]["alpha"]["answers"], direct["arms"]["alpha"]["answers"])

    def test_without_recorded_provenance_exactly_those_fields_differ(self):
        replay, result = self.replayed(self.rows_dir(), 0)
        R.restore_provenance(result, replay, "x" * 64)
        paths = R.differences(result, self.direct(replay))
        self.assertTrue(paths)
        self.assertTrue(all(p.split(":")[0].split(".")[-1] in ("answers", "answers_sha256") or p.startswith("engine")
                            for p in paths), paths)

    def test_a_changed_metric_is_caught(self):
        result, direct = self.check_round_trip(self.rows_dir(), 0)
        changed = copy.deepcopy(direct)
        changed["arms"]["alpha"]["overall"]["metrics"]["recall"]["mean"] += 1e-6
        diff = R.differences(result, changed)
        self.assertEqual(len(diff), 1)
        self.assertTrue(diff[0].startswith("arms.alpha.overall.metrics.recall.mean"))

    def test_rows_with_text_are_refused(self):
        for field in ("answer", "explanation", "question", "reference", "reason"):
            with self.subTest(field=field), self.assertRaises(R.ReplayError):
                shutil.rmtree(self.tmp / "rows", ignore_errors=True)
                R.load_rows(self.rows_dir(extra={field: "text"}))

    def test_a_changed_rows_file_is_refused(self):
        rows = self.rows_dir()
        path = rows / "alpha_retrieval.jsonl"
        path.write_text(path.read_text().replace("COP_10k_2023.pdf|page_8|chunk_1", "COP_10k_2023.pdf|page_9|chunk_1"))
        with self.assertRaises(R.ReplayError):
            R.load_rows(rows)

    def test_a_blank_answer_stays_blank(self):
        self.assertEqual(R.record({"question_id": "q", "run_arm": "a", "passage_ids": [], "answer_blank": True,
                                   **{f: 0 for f in S.COST_FIELDS}})["answer"], "")
        self.assertTrue(R.record({"question_id": "q", "run_arm": "a", "passage_ids": [], "answer_blank": False,
                                  **{f: 0 for f in S.COST_FIELDS}})["answer"].strip())


class CommittedRows(unittest.TestCase):
    """The committed rows themselves: no text fields, and every file matches its checksum."""

    def test_committed_rows_load(self):
        if not (R.ROWS / "MANIFEST.json").is_file():
            self.skipTest("no committed rows")
        manifest, rows = R.load_rows(R.ROWS)
        self.assertEqual(sum(len(v) for v in rows.values()), sum(f["rows"] for f in manifest["files"].values()))


if __name__ == "__main__":
    unittest.main()
