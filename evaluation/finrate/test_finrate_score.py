"""SUPPLEMENTARY Fin-RATE scoring on synthetic records only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.finrate import score as s


class ScoringTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.results = Path(tmp.name)
        self.pop = (["a", "b"], {"a": "EC-QA", "b": "DR-QA"}, {"a": ["x", "y"], "b": ["z"]})
        for arm in ["one", "two"]:
            (self.results / arm).mkdir()
        self.record = dict(question_id="a", arm="one", dataset="finrate", answer="answer",
                           passage_ids=["n", "x"] + ["n"] * 8 + ["y"], citations=["x"],
                           input_tokens=10, output_tokens=2, cost_usd=0.1, latency_ms=10)
        self.write("one", self.record)
        self.write("two", dict(self.record, arm="two", passage_ids=["x", "y"]))

    def write(self, arm, *records):
        (self.results / arm / "answers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))

    def run_score(self):
        with patch.object(s, "population", return_value=self.pop):
            return s.score("retrieval", ["one", "two"], self.results)

    def test_paired(self):
        report = self.run_score()
        self.assertIn("SUPPLEMENTARY", report["status"])
        group = report["groups"]["all"]
        self.assertEqual(group["arms"]["one"]["missing"], 1)
        metrics = group["arms"]["one"]["metrics"]
        for key, expected in {"recall": .25, "mrr": .25, "chain": 0, "citation_precision": .5}.items():
            self.assertEqual(metrics[key]["mean"], expected)
        diff = group["paired"]["one - two"]["metrics"]["chain"]
        self.assertEqual(diff["mean_diff"], -.5)
        self.assertEqual(diff["bootstrap_ci95"], [-1, 0])
        self.assertEqual(report, self.run_score())
        self.assertEqual(report["arms"]["one"]["overall"], group["arms"]["one"])
        self.assertEqual(report["arms"]["one"]["by"]["task"]["EC-QA"], report["groups"]["EC-QA"]["arms"]["one"])
        self.assertEqual((report["arms"]["one"]["records"], report["arms"]["one"]["complete"]), (1, False))
        self.assertEqual(report["paired"][0]["overall"], group["paired"]["one - two"])

    def test_error_rates(self):
        meta = {"x": ("VLO", "2025-02-26", "10-K"), "y": ("PSX", "2025-02-19", "10-K"), "z": ("RL", "2024-05-20", "10-K"),
                "n": ("VLO", "2024-02-22", "10-K"), "w": ("FIGS", "2025-03-01", "10-K")}
        rates = s.error_rates(["x", "y"], dict(self.record, passage_ids=["x", "n", "w", "y"], citations=["n", "w"]), meta)
        self.assertEqual(rates, {"context_wrong_company": .25, "context_wrong_filing": .25,
                                 "cited_wrong_company": .5, "cited_wrong_filing": .5})
        self.assertEqual(s.error_rates(["x"], None, meta)["context_wrong_company"], 0.0)
        self.assertEqual(s.error_rates(["x"], dict(self.record, passage_ids=["unknown"], citations=[]), meta),
                         dict.fromkeys(s.ERROR_METRICS, 0.0))
        with patch.object(s, "population", return_value=self.pop):
            report = s.score("retrieval", ["one", "two"], self.results, meta=meta)
            plain = s.score("retrieval", ["one", "two"], self.results, meta=None)
        one = report["groups"]["all"]["arms"]["one"]["metrics"]
        self.assertEqual(one["context_wrong_filing"]["mean"], .45)  # a: 9 of 10 context passages are "n" (VLO, other filing)
        self.assertIn("lower is better", report["error_metrics"])
        self.assertNotIn("context_wrong_company", plain["groups"]["all"]["arms"]["one"]["metrics"])

    def test_rejects_mixed_runs(self):
        for changes in [{"question_id": "dev"}, {"arm": "two"}, {"dataset": "other"}, {"cost_usd": -1}]:
            self.write("one", dict(self.record, **changes))
            with self.assertRaises(ValueError):
                self.run_score()
        self.write("one", self.record, self.record)
        with self.assertRaises(ValueError):
            self.run_score()

    def test_window_audit(self):
        from engine.hybrid.finrate_windows import VERSION

        item = dict(self.record, passage_ids=["x"], window_ids=["x@0:100"],
                    citation_window_ids=["x@0:100"], window_version=VERSION)
        self.write("one", item)
        path = self.results / "one/answers.jsonl"
        self.assertEqual(s.load(path, "one", {"a"}, VERSION)["a"], item)
        with self.assertRaises(ValueError):
            s.load(path, "one", {"a"})
        self.write("one", dict(item, citation_window_ids=["x@1:2"]))
        with self.assertRaises(ValueError):
            s.load(path, "one", {"a"}, VERSION)
        # A citation of an unretrieved parent has no window; a null window must not pass.
        self.write("one", dict(item, citations=["y"], citation_window_ids=[None]))
        with self.assertRaises(ValueError):
            s.load(path, "one", {"a"}, VERSION)

    def test_dr_partition(self):
        dev, tasks, gold = s.population("dev", True)
        test, _, _ = s.population("test")
        self.assertFalse(set(dev) & set(test))
        self.assertEqual(len(dev + test), 257)
        self.assertTrue(all(tasks[q] == "DR-QA" and len(gold[q]) == 1 for q in dev + test))
