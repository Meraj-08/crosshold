"""Synthetic answers only. The sole executable on the test PATH is a fake Codex."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.finrate import rejudge_codex as r

MOCK = r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
root = Path(__file__).parent
assert "OPENAI_API_KEY" not in os.environ
if args == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit()
assert args[0] == "exec" and args[args.index("-m")+1] == "gpt-5.6-luna"
assert args[-1] == "-" and "shell_tool" in args and "--ephemeral" in args
assert json.loads(Path(args[args.index("--output-schema")+1]).read_text())["required"] == ["response"]
prompt = sys.stdin.read()
assert prompt == (root / "expected").read_text()
calls = root / "calls"
n = 1 + (int(calls.read_text()) if calls.exists() else 0)
calls.write_text(str(n))
mode = (root / "mode").read_text()
if mode == "interrupt":
    mode = "429" if n == 2 else "ok"
if mode in ("429", "usage_limit"):
    print(mode, file=sys.stderr)
    sys.exit(1)
matched = int(mode == "ok" or (mode == "retry" and n > 1))
text = f"KEY POINTS SUMMARY: matched={matched}; partial=0; missing={1-matched}; incorrect=0\nPRIMARY_GROUP: NONE\nPRIMARY_SUBTYPE: NONE\nVERDICT: CORRECT"
if mode in ("untagged", "badlabel"):
    text = text.replace("VERDICT: CORRECT", "VERDICT: FAILURE" if mode == "untagged" else "VERDICT: ERROR")
Path(args[args.index("-o")+1]).write_text(json.dumps({"response": text}))
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 3}}))
'''


class RejudgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        binary = self.root / "codex"
        binary.write_text("#!" + sys.executable + "\n" + MOCK)
        binary.chmod(0o700)
        self.enterContext(patch.dict(os.environ, PATH=str(self.root), OPENAI_API_KEY="fake",
                                     CROSSHOLD_JUDGE_TRANSPORT="codex"))
        self.enterContext(patch.object(r.paper, "paper_items",
                                      side_effect=lambda ids: {q: ("question", "private gold", ["point"]) for q in ids}))
        (self.root / "expected").write_text(r.paper.judge_prompt("question", "private gold", "candidate", ["point"]))
        self.mode = self.root / "mode"
        self.calls = self.root / "calls"
        self.parent = r.paper.sample(r.paper.finrate.population("retrieval")[0], 200)
        for arm in r.paper.JUDGED:
            path = r.answer_path(self.root, arm)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(dict(question_id=q, arm=arm,
                                                    answer="" if arm == "vector" else "candidate")) + "\n"
                                    for q in reversed(self.parent)))

    def test_sample_reask_and_replay(self):
        self.mode.write_text("retry")
        with self.assertRaisesRegex(ValueError, "Cache miss"):
            r.run(self.root, self.cache)
        self.assertFalse(self.calls.exists())
        result = r.run(self.root, self.cache, live=True)
        ids = result["sample"]["ids"]
        self.assertEqual(r.paper.digest(ids), "1f08614fa8d73ce4951a4118aa2ec7d1113fd18403d711201892bb60f0b93657")
        self.assertEqual(set(ids) - set(self.parent), set())
        self.assertEqual(json.loads((self.cache / "sample.json").read_text())["ids"], ids)
        self.assertNotIn("private gold", json.dumps(result))
        table = result["accuracy"]["sample"]
        self.assertEqual(len(table["paired"]), 4)
        self.assertEqual(table["vector"]["all"]["failure"], 100)
        self.assertEqual(table["hybrid"]["all"]["accuracy"], 100)
        self.assertEqual(table["paired"]["vector - hybrid"]["all"]["bootstrap_ci95"], [-1, -1])
        self.assertEqual(result, r.run(self.root, self.cache))
        self.assertEqual(self.calls.read_text(), "2")
        self.assertEqual(len(list(self.cache.glob("*.[12].json"))), 2)

    def test_limits_stop_without_retry(self):
        for n, mode in enumerate(("429", "usage_limit"), 1):
            self.mode.write_text(mode)
            with self.assertRaisesRegex(RuntimeError, "rate limited|subscription limit"):
                r.run(self.root, self.cache, live=True)
            self.assertEqual(self.calls.read_text(), str(n))

    def test_resume_after_interruption(self):
        self.mode.write_text("interrupt")
        provider = r.codex_judge.Codex(r.MODEL, workers=1)
        self.cache.mkdir()
        jobs = {key: ((self.root / "expected").read_text(), 1) for key in ("a", "b", "c")}
        with self.assertRaises(r.codex_judge.RateLimited):
            r.grade(jobs, self.cache, provider, True, {})[0]
        self.assertEqual(self.calls.read_text(), "2")
        self.assertTrue((self.cache / "a.1.json").exists())
        self.mode.write_text("ok")
        self.assertEqual(r.grade(jobs, self.cache, provider, True, {})[0], dict.fromkeys(jobs, "CORRECT"))
        self.assertEqual(self.calls.read_text(), "4")

    def test_reask_is_bounded_across_restarts(self):
        self.mode.write_text("invalid")
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "Two inconsistent"):
                r.run(self.root, self.cache, live=True)
        self.assertEqual(self.calls.read_text(), "2")

    def test_untagged_limit_and_private_audit(self):
        self.mode.write_text("untagged")
        provider = r.codex_judge.Codex(r.MODEL, workers=1)
        self.cache.mkdir()
        jobs = {"a": ((self.root / "expected").read_text(), 1)}
        owners = {"a": [(arm, "q") for arm in r.paper.JUDGED]}
        results, counts = r.grade(jobs, self.cache, provider, True, owners)
        self.assertEqual(results, {"a": "FAILURE"})
        self.assertEqual(counts, dict.fromkeys(r.paper.JUDGED, 1))
        report = json.loads((self.cache / "untagged.json").read_text())
        self.assertEqual(len(report), 5)
        self.assertEqual(report[0]["question_id"], "q")
        self.assertEqual(report[0]["tag"], "UNTAGGED")
        self.assertEqual(len(report[0]["raw_replies"]), 2)
        owners["a"].append(("hybrid", "q2"))
        with self.assertRaisesRegex(ValueError, "More than five"):
            r.grade(jobs, self.cache, provider, False, owners)
        self.assertEqual(self.calls.read_text(), "2")

    def test_untagged_requires_two_all_missing_failures_with_group_none(self):
        provider = r.codex_judge.Codex(r.MODEL, workers=1)
        self.cache.mkdir()
        text = ("KEY POINTS SUMMARY: matched=0; partial=0; missing=1; incorrect=0\n"
                "PRIMARY_GROUP: NONE\nVERDICT: FAILURE")
        for other in (text.replace("FAILURE", "PARTIAL"), text.replace("NONE", "INVALID"),
                      text.replace("partial=0; missing=1", "partial=1; missing=0")):
            for pair in ((text, other), (other, text)):
                for i, reply in enumerate(pair, 1):
                    r.save(self.cache / f"a.{i}.json", {"reply": json.dumps({"response": reply})})
                with self.assertRaisesRegex(ValueError, "Unresolved error tagging"):
                    r.grade({"a": ("prompt", 1)}, self.cache, provider, False, {"a": [("hybrid", "q")]})
        self.assertFalse(self.calls.exists())

    def test_invalid_label_stops_before_reask(self):
        self.mode.write_text("badlabel")
        with self.assertRaisesRegex(ValueError, "Invalid verdict label"):
            r.run(self.root, self.cache, live=True)
        self.assertEqual(self.calls.read_text(), "1")

    def test_guards_before_calls(self):
        with self.assertRaises(ValueError):
            r.run(self.root, self.cache, workers=5, live=True)
        with patch.dict(os.environ, CROSSHOLD_JUDGE_TRANSPORT="openai"), self.assertRaises(ValueError):
            r.run(self.root, self.cache, live=True)
        path = r.answer_path(self.root, "paper_rag_bm25")
        path.write_text("")
        with self.assertRaisesRegex(ValueError, "missing 200"):
            r.run(self.root, self.cache, live=True)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
