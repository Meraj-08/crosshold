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


class JudgeFixture(unittest.TestCase):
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


class JudgeTests(JudgeFixture):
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


# A real subprocess with no network, using a temporary executable instead of a Codex installation.
MOCK_CODEX = r"""
import json, os, sys
from pathlib import Path

root = Path(__file__).parent
args = sys.argv[1:]
assert "OPENAI_API_KEY" not in os.environ and "CODEX_API_KEY" not in os.environ
if args == ["login", "status"]:
    print("Logged in using " + ("API key" if (root / "api").exists() else "ChatGPT"))
    sys.exit(0)
assert args[0] == "exec" and args[args.index("-m")+1] == "gpt-5.6-luna"
assert args[args.index("--sandbox")+1] == "read-only"
assert all(x in args for x in ["--ephemeral", "--ignore-user-config", "approval_policy=\"never\"",
                               "shell_tool", "apps", "hooks", 'web_search="disabled"'])
assert sys.stdin.read() == "" and not any("reference" in arg for arg in args)
path = Path(json.loads(next(a.split("=", 1)[1] for a in args if a.startswith("model_instructions_file="))))
assert path.parent.resolve() == Path.cwd()
rubric, data = path.read_text().split("\n\n")
item = json.loads(data)
assert set(item) == {"question", "candidate", "reference"}
assert "hidden_" not in data and "secret-id" not in data
schema = json.loads(Path(args[args.index("--output-schema")+1]).read_text())
assert set(schema["required"]) == {"label", "score", "reason"} and not schema["additionalProperties"]
with (root / "calls").open("a") as f:
    print(item["question"], file=f)
if (root / "quota").exists():
    print("usage_limit_reached", file=sys.stderr)
    sys.exit(1)
if (root / "limit").exists():
    (root / "limit").unlink()
    print("429 rate limit", file=sys.stderr)
    sys.exit(1)
if item["question"] == "Q2" and (root / "fail").exists():
    print("model_not_found", file=sys.stderr)
    sys.exit(1)
if (root / "tool").exists():
    print(json.dumps({"type":"item.started","item":{"type":"command_execution"}}))
if (root / "wrong").exists():
    print(json.dumps({"type":"turn.started","model":"another-model"}))
print(json.dumps({"type":"turn.completed","usage":{"input_tokens":42,"output_tokens":7}}))
Path(args[args.index("-o")+1]).write_text(json.dumps({"label":"Correct","score":10,"reason":"Fixture."}))
"""


class CodexTests(JudgeFixture):
    def configure(self, workers=2):
        import os

        binary = self.root / "codex"
        binary.write_text("#!" + sys.executable + "\n" + MOCK_CODEX)
        binary.chmod(0o700)
        with patch.dict(os.environ, {"PATH": str(self.root), "CROSSHOLD_JUDGE_TRANSPORT": "codex",
                                     "OPENAI_API_KEY": "must-be-removed", "CODEX_API_KEY": "must-be-removed"}):
            self.model = judge["select_provider"]("gpt-5.6-luna", workers)
        # Use a separate root so the mocked executable cannot collide with the transport directory.
        self.labels = self.root / "private-results" / "codex" / self.model.name / self.labels.name

    def evaluate(self):
        judge["run"](self.args, self.model, self.source, self.root / "private-results")

    def test_resume_after_failed_window_and_cache_only_replay(self):
        self.configure()
        self.assertEqual(self.labels.name, "522dfc3008e3e8d543053e128c6d5deff83cb5693df433f96bc188282d0356a8")
        (self.root / "fail").touch()
        with self.assertRaisesRegex(RuntimeError, "No fallback"):
            self.evaluate()
        self.assertEqual(len(list((self.labels / "cache").glob("*.json"))), 1)
        self.assertFalse((self.labels / "hidden_one/test.json").exists())
        (self.root / "fail").unlink()
        self.evaluate()
        self.assertEqual(sorted((self.root / "calls").read_text().splitlines()), ["Q1", "Q2", "Q2"])
        self.args.live, self.args.cap_usd = False, Decimal(0)
        (self.root / "codex").unlink()
        self.evaluate()
        result, _ = self.summarize()
        manifest = json.loads((self.labels / "manifest-test.json").read_text())
        self.assertEqual(manifest["judge"], result["judge"])
        for entry in [*json.loads((self.labels / "hidden_two/test.json").read_text())["labels"].values(),
                      manifest["judge"]]:
            self.assertEqual((entry["model"], entry["transport"], entry["billing"]),
                             ("gpt-5.6-luna", "codex", "subscription"))
        cached = json.loads(next((self.labels / "cache").glob("*.json")).read_text())
        self.assertEqual((cached["cost_usd"], cached["input_tokens"], cached["output_tokens"]), ("0", 42, 7))

    def test_live_and_login_guards(self):
        self.configure()
        self.args.live = False
        with self.assertRaisesRegex(ValueError, "live"):
            self.evaluate()
        self.args.live, self.args.cap_usd = True, Decimal(0)
        with self.assertRaisesRegex(ValueError, "cap"):
            self.evaluate()
        self.args.cap_usd = Decimal("0.01")
        (self.root / "api").touch()
        with self.assertRaisesRegex(RuntimeError, "ChatGPT login"):
            self.evaluate()
        self.assertFalse((self.root / "calls").exists())

    def test_rate_limit_then_success(self):
        self.configure(1)
        (self.root / "limit").touch()
        with patch("codex_judge.time.monotonic", side_effect=range(0, 1000, 10)), patch("codex_judge.time.sleep") as pause:
            self.evaluate()
        pause.assert_called()
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 3)

    def test_quota_exhaustion_stops_without_retry(self):
        self.configure(1)
        (self.root / "quota").touch()
        with self.assertRaisesRegex(RuntimeError, "quota resets"):
            self.evaluate()
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 1)

    def test_reject_tools_and_wrong_model(self):
        self.configure(1)
        for flag, message in [("wrong", "different model"), ("tool", "tool event")]:
            (self.root / flag).touch()
            with self.assertRaisesRegex(RuntimeError, message):
                self.evaluate()
            (self.root / flag).unlink()
