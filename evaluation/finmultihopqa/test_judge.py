"""Offline evaluator tests. No provider credentials or network needed."""
import json
import runpy
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score

judge = runpy.run_path(str(HERE / "judge.py"))
FROZEN = HERE / "fixtures" / "frozen"
IDS = json.loads((FROZEN / "test_ids.json").read_text())


class Fake:
    name = "fake"
    reserve = Decimal("0.02")

    def __init__(self):
        self.calls = []

    def reply(self, prompt, item):
        self.calls.append((prompt, item))
        correct = item["candidate"] == item["reference"]
        reply = {"label": "Correct" if correct else "Partial", "score": 10 if correct else 6,
                 "reason": "Synthetic verdict."}
        return json.dumps(reply), 25, 15, Decimal("0.01")


class JudgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.parquet"
        pq.write_table(pa.table({"id": IDS, "question": ["Q1", "Q2"], "answer": ["yes", "private"]}),
                       self.source)
        self.args = SimpleNamespace(arms=["hidden_one", "hidden_two"], results_dir=self.root,
                                    split="test", frozen_dir=FROZEN, seed=42, live=True, cap_usd=Decimal(1))
        self.model = Fake()
        self.labels = self.root / "fake" / judge["digest"](judge["PROMPT"])
        self.write("hidden_one", ["yes", "some"])
        self.write("hidden_two", ["yes"])

    def write(self, arm, answers):
        path = self.root / arm
        path.mkdir(exist_ok=True)
        with (path / "answers.jsonl").open("w") as out:
            for q, answer in zip(IDS, answers):
                row = dict(question_id=q, answer=answer, arm=arm, dataset=score.DATASET,
                           citations=["secret-citation"], passage_ids=["secret-id"], explanation="secret",
                           graph_paths=["secret-path"], input_tokens=1, output_tokens=1, latency_ms=1, cost_usd=0)
                print(json.dumps(row), file=out)

    def evaluate(self):
        judge["run"](self.args, self.model, self.source, self.root)

    def summarize(self):
        return score.score("test", self.args.arms, self.root, FROZEN, labels_dir=self.labels)

    def test_blind_dedup_seed_and_replay(self):
        self.evaluate()
        self.assertEqual(len(self.model.calls), 2)
        for prompt, item in self.model.calls:
            self.assertEqual(set(item), {"question", "candidate", "reference"})
            for excluded in ["hidden_one", "hidden_two", "secret", *IDS]:
                self.assertNotIn(excluded, prompt + json.dumps(item))
        self.args.arms.reverse()
        other = Fake()
        judge["run"](self.args, other, self.source, self.root / "repeat")
        self.assertEqual(other.calls, self.model.calls)
        self.args.live = False
        self.args.cap_usd = Decimal(0)
        self.evaluate()
        self.assertEqual(len(self.model.calls), 2)
        for path in self.labels.rglob("*.json"):
            self.assertNotIn("private", path.read_text())
        entry = json.loads(next((self.labels / "cache").glob("*.json")).read_text())
        self.assertEqual((entry["input_tokens"], entry["output_tokens"], entry["cost_usd"]), (25, 15, "0.01"))
        self.assertGreaterEqual(entry["latency_ms"], 0)

    def test_spend_reserved_before_call_and_resume(self):
        self.args.cap_usd = Decimal("0.019")
        with self.assertRaisesRegex(ValueError, "cap"):
            self.evaluate()
        self.assertFalse(self.model.calls)
        self.args.cap_usd = Decimal("0.02")
        with self.assertRaisesRegex(ValueError, "cap"):
            self.evaluate()
        self.assertEqual(len(self.model.calls), 1)
        self.assertFalse((self.labels / "hidden_one/test.json").exists())
        self.evaluate()
        self.assertEqual(len(self.model.calls), 2)

    def test_real_adapter_requires_opt_in_and_cap(self):
        self.model = judge["OpenAI"]("gpt-5.4-mini-2026-03-17")
        with patch.object(self.model, "reply") as send:
            self.args.live = False
            with self.assertRaisesRegex(ValueError, "live"):
                self.evaluate()
            self.args.live = True
            self.args.cap_usd = Decimal("0.001")
            with self.assertRaisesRegex(ValueError, "cap"):
                self.evaluate()
            send.assert_not_called()

    def test_score_integration(self):
        self.evaluate()
        result, rows = self.summarize()
        arm = result["arms"]["hidden_one"]
        metrics = arm["overall"]["metrics"]
        self.assertEqual(metrics["answer_correct"]["mean"], 0.5)
        self.assertEqual(metrics["answer_partial"]["mean"], 0.5)
        self.assertEqual(metrics["answer_score"], {"mean": 8, "ci95": [0, 10]})
        self.assertEqual(rows["hidden_two"][IDS[1]]["values"]["answer_score"], 0)
        self.assertEqual(result["paired"][0]["overall"]["metrics"]["answer_score"]["mean_diff"], 3)
        for dim in score.DIMENSIONS:
            group = next(iter(result["paired"][0]["by"][dim].values()))
            self.assertIn("answer_correct", group["metrics"])
        self.assertIn("Score / 10", score.render(result))
        self.write("hidden_one", ["changed"])
        with self.assertRaisesRegex(score.ScoreError, "do not match"):
            self.summarize()

    def test_reject_inconsistent_labels(self):
        for label, value in [("Correct", 9), ("Partial", 0), ("Incorrect", -1), ("Correct", 11),
                             ("Partial", True), ("unknown", 5)]:
            with self.assertRaises(score.ScoreError):
                score.answer_metrics({"label": label, "score": value})

    def test_stand_in_and_blank(self):
        self.model = judge["StandIn"]()
        self.args.live = False
        self.write("hidden_two", ["   "])
        self.evaluate()
        result, rows = score.score("test", self.args.arms, self.root, FROZEN,
                                    labels_dir=self.root / "offline" / self.labels.name)
        self.assertEqual(result["judge"]["model"], "offline")
        self.assertEqual(rows["hidden_two"][IDS[0]]["values"]["answer_score"], 0)
        self.assertEqual(rows["hidden_one"][IDS[0]]["values"]["answer_score"], 10)
