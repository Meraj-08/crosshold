"""Tests for evaluate.py (make eval, make eval-fresh) on made-up saved runs in a temporary root.
Run from the repository root: uv run python -m unittest discover -s evaluation/finmultihopqa -t .

No network and no spending: building the Anthropic SDK client fails the test, real models are only ever
reached through a fake client, and the judge is the offline stand-in.
"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))
import evaluate as E
import score as S
from engine import manifest as M
from engine.generation import run as G
from engine.generation.context import SYSTEM_PROMPT, prompt_checksum
from engine.generation.tests.support import (DEV, FM, PRICED_MODEL, QUESTIONS, REPORTED, CountingRetrieve, Transport, build_root,
                                             fake_client, register_retrieve)

try:
    import pyarrow as pa
    import pyarrow.parquet as pq
except ImportError:                                                   # the scorer itself needs no packages; this file does
    pa = None


@unittest.skipUnless(pa, "needs the project environment (pyarrow)")
class Case(unittest.TestCase):
    def setUp(self):
        self.root = build_root(Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.root)
        for patcher in (mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("a test tried to build the real API client")),
                        mock.patch.dict(os.environ, {"CROSSHOLD_ROOT": str(self.root)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.results = self.root / "results" / FM
        self.transport = Transport(citations=["P1"], input_tokens=1000, output_tokens=100)

    def save_stand_in(self, split="dev", arm="standin"):
        return G.run(split=split, arm=arm, root=self.root, log=lambda *_: None)

    def fake_api(self, transport=None):
        transport = transport or self.transport
        return mock.patch.object(G, "api_client", lambda model, cache_dir, **o: fake_client(cache_dir, transport, model=model, **o))

    def save_real(self, arm="hybrid", split="dev"):
        """A saved run of a priced model, made through a fake client: $0.00015 per question at list price."""
        spec = register_retrieve("counting", CountingRetrieve())
        with self.fake_api():
            return G.run(split=split, arm=arm, retrieve=spec, model=PRICED_MODEL, allow_api_calls=True, max_usd=1.0, root=self.root,
                         log=lambda *_: None)

    def evaluate(self, split="dev", **options):
        return E.evaluate(split, root=self.root, log=lambda *_: None, **options)

    def snapshot(self, *arms):
        return {p: p.read_bytes() for arm in arms for p in (self.results / arm).iterdir()}


class Replay(Case):
    def test_reproduces_the_saved_answers_with_no_model_call(self):
        self.save_stand_in()
        self.save_real()
        before = self.snapshot("standin", "hybrid")
        calls = len(self.transport.calls)
        manifest = self.evaluate()
        self.assertEqual((manifest["kind"], manifest["mode"], manifest["split"], manifest["complete"]), ("evaluation", "replay", "dev", True))
        self.assertTrue(manifest["reproduced_saved_answers"])
        self.assertEqual(sorted(manifest["arms"]), ["hybrid", "standin"])
        for arm, block in manifest["arms"].items():
            self.assertTrue(block["matches_saved_answers"] and block["prompt_unchanged"], arm)
            self.assertEqual((block["replay"]["model_calls"], block["replay"]["replies_from_disk"], block["replay"]["paid_usd"]), (0, 3, 0.0))
            self.assertEqual(block["produced"]["answers"]["sha256"], block["saved"]["answers"]["sha256"])
        self.assertEqual(len(self.transport.calls), calls)                       # the model was not asked again
        self.assertEqual(self.snapshot("standin", "hybrid"), before)             # nothing saved was touched
        self.assertTrue(manifest["stand_in"])                                    # one of the two arms is a stand-in

    def test_measured_cost_is_reported_apart_from_replay_time(self):
        self.save_real()
        manifest = self.evaluate()
        measured, replay = manifest["measured"], manifest["replay"]
        self.assertIn("when they were first made", measured["what"])
        self.assertEqual(measured["answers_cost_usd"], 0.00045)                  # three answers at $0.00015
        self.assertEqual(measured["by_arm"]["hybrid"]["input_tokens"], 3000)
        self.assertIsNotNone(measured["by_arm"]["hybrid"]["latency_ms_median"])
        self.assertIn("not a measurement of the system", replay["what"])
        self.assertEqual((replay["model_calls"], replay["paid_usd"], replay["max_usd"]), (0, 0.0, None))
        self.assertGreaterEqual(replay["generation_seconds"], 0)
        self.assertNotIn("this_run", manifest)
        self.assertFalse(manifest["stand_in"])

    def test_the_manifest_carries_every_block(self):
        self.save_real()
        (self.root / "datasets" / FM / "frozen" / "manifest.json").write_text(json.dumps({"corpus_sha256": "x"}))
        manifest = self.evaluate()
        self.assertEqual(manifest["engine"], M.engine_state())
        self.assertEqual(manifest["environment"], M.environment())
        self.assertEqual(sorted(manifest["frozen"]), ["companies.json", "dev_ids.json", "gold_passages.json", "manifest.json",
                                                      "retrieval_ids.json", "test_ids.json"])
        self.assertEqual(manifest["frozen"]["dev_ids.json"]["sha256"], M.sha256(self.root / "datasets" / FM / "frozen" / "dev_ids.json"))
        self.assertEqual(sorted(manifest["inputs"]), ["corpus", "ingest", "questions", "twins"])
        answer = manifest["prompts"]["answer"]
        self.assertEqual((answer["sha256"], answer["system"]), (prompt_checksum(), SYSTEM_PROMPT))
        self.assertEqual(manifest["models"], {"answer": {"hybrid": PRICED_MODEL}, "judge": None})
        settings = manifest["settings"]
        self.assertEqual((settings["arms"], settings["k"], settings["bootstrap"]), (["hybrid"], 10, {"reps": 2000, "seed": 20261213}))
        self.assertEqual(settings["context"], {"hybrid": {"context_budget": 6000, "top_k": 10}})
        arm = manifest["arms"]["hybrid"]
        self.assertEqual(arm["saved"]["manifest"]["sha256"], M.sha256(self.results / "hybrid" / "manifest.json"))
        self.assertEqual(arm["saved"]["engine_commits"], [M.engine_state()["commit"]])
        out = self.results / "eval" / "dev"
        self.assertEqual(json.loads((out / "manifest.json").read_text()), manifest)
        for name in ("scores.json", "report.txt", "rows.jsonl"):
            self.assertEqual(manifest["outputs"][name], M.file_record(out / name, self.root))
        text = (out / "manifest.json").read_text()
        for private in (str(self.root), str(Path.home())):
            self.assertNotIn(private, text)

    def test_the_scores_are_the_scorer_s_own(self):
        self.save_stand_in()
        self.save_real()
        self.evaluate()
        saved = json.loads((self.results / "eval" / "dev" / "scores.json").read_text())
        direct, _ = S.score("dev", ["hybrid", "standin"], self.results, self.root / "datasets" / FM / "frozen")
        self.assertEqual(saved["arms"]["hybrid"]["overall"]["metrics"], json.loads(json.dumps(direct["arms"]["hybrid"]["overall"]["metrics"])))
        self.assertEqual(saved["paired"][0]["overall"]["metrics"]["recall"]["bootstrap_ci95"],
                         direct["paired"][0]["overall"]["metrics"]["recall"]["bootstrap_ci95"])
        self.assertEqual(len((self.results / "eval" / "dev" / "rows.jsonl").read_text().splitlines()), 6)
        self.assertNotIn("|page_", (self.results / "eval" / "dev" / "rows.jsonl").read_text())

    def test_a_changed_answers_file_is_caught(self):
        self.save_real()
        path = self.results / "hybrid" / "answers.jsonl"
        records = [json.loads(line) for line in path.read_text().split("\n") if line]
        records[1]["answer"] = "Edited by hand after the run."
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        manifest = self.evaluate()
        self.assertFalse(manifest["arms"]["hybrid"]["matches_saved_answers"])
        self.assertEqual((manifest["reproduced_saved_answers"], manifest["complete"]), (False, False))

    def test_a_missing_saved_reply_is_reported_and_never_fetched(self):
        self.save_real()
        shutil.rmtree(self.root / ".cache" / "generation")                       # the saved replies are gone
        manifest = self.evaluate()
        block = manifest["arms"]["hybrid"]
        self.assertEqual((block["replay"]["not_cached"], block["replay"]["model_calls"], block["produced"]["counts"]["answered"]), (3, 0, 0))
        self.assertEqual((manifest["complete"], manifest["replay"]["paid_usd"]), (False, 0.0))

    def test_a_missing_saved_retrieval_is_reported_and_never_looked_up(self):
        retrieve = CountingRetrieve()
        spec = register_retrieve("counting", retrieve)
        with self.fake_api():
            G.run(split="dev", arm="hybrid", retrieve=spec, model=PRICED_MODEL, allow_api_calls=True, max_usd=1.0, root=self.root, log=lambda *_: None)
        shutil.rmtree(self.root / ".cache" / "retrieval")
        manifest = self.evaluate()
        self.assertEqual(len(retrieve.calls), 3)                                 # the retriever was not called again
        self.assertEqual((manifest["arms"]["hybrid"]["produced"]["counts"]["failed"], manifest["complete"]), (3, False))

    def test_each_evaluation_starts_from_clean_scratch(self):
        self.save_stand_in()
        first = self.evaluate()
        second = self.evaluate()
        self.assertEqual(second["arms"]["standin"]["replay"]["replies_from_disk"], 3)   # replayed again, not skipped as already done
        self.assertEqual(first["arms"]["standin"]["produced"]["answers"], second["arms"]["standin"]["produced"]["answers"])

    def test_a_changed_prompt_is_flagged(self):
        self.save_stand_in()
        with mock.patch.object(E, "prompt_checksum", return_value="0" * 64):     # the checksum is what the manifest compares
            self.assertFalse(self.evaluate()["arms"]["standin"]["prompt_unchanged"])

    def test_arms_bound_to_offline_callables_replay_too(self):
        """The graph and vector stand-ins are saved under a source such as offline_vector_retrievers[standin_vector],
        which cannot be imported by name. A replay needs no retriever, so it must still work."""
        from engine.hybrid.vector_arms import offline_vector_retrievers
        corpus_file = str(self.root / "data" / FM / "corpus.jsonl")
        for arm, retrieve in offline_vector_retrievers(FM, corpus_file).items():
            saved = G.run(split="dev", arm=arm, retrieve=retrieve, root=self.root, log=lambda *_: None)
            self.assertEqual(saved["retrieve"], f"engine.hybrid.vector_arms:offline_vector_retrievers[{arm}]")
        manifest = self.evaluate()
        self.assertEqual(sorted(manifest["arms"]), ["standin_vector", "standin_vector_filtered"])
        self.assertTrue(manifest["reproduced_saved_answers"] and manifest["stand_in"])
        for arm, block in manifest["arms"].items():
            self.assertEqual((block["retrieve"], block["replay"]["replies_from_disk"]), (f"engine.hybrid.vector_arms:offline_vector_retrievers[{arm}]", 3))
        with self.assertRaisesRegex(E.Refused, "not an importable module:function"):
            self.evaluate(fresh=True)                                            # regenerating needs the real callable; a replay does not


class SavedRuns(Case):
    def test_only_generation_runs_of_the_split_are_found(self):
        self.save_stand_in()
        self.save_stand_in(split="retrieval", arm="standin_reported")
        self.evaluate()                                                          # leaves results/<dataset>/eval/dev/manifest.json behind
        (self.results / "ingest" / "stand-in").mkdir(parents=True)
        (self.results / "ingest" / "stand-in" / "manifest.json").write_text(json.dumps({"kind": "ingest", "mode": "stand-in"}))
        self.assertEqual(list(E.saved_runs(self.root, "dev")), ["standin"])
        self.assertEqual(list(E.saved_runs(self.root, "retrieval")), ["standin_reported"])
        self.assertEqual(E.saved_runs(self.root, "test"), {})
        self.assertEqual(E.ingest_manifests(self.root)[0]["mode"], "stand-in")

    def test_refusals(self):
        with self.assertRaisesRegex(E.Refused, "no saved dev runs"):
            self.evaluate()
        self.save_stand_in()
        with self.assertRaisesRegex(E.Refused, "no saved dev run for: hybrid. Saved: standin"):
            self.evaluate(arms=["hybrid"])
        with self.assertRaisesRegex(E.Refused, "--split must be one of"):
            self.evaluate(split="all")
        with self.assertRaisesRegex(E.Refused, "only apply to a fresh evaluation"):
            self.evaluate(real_api=True, max_usd=5)
        self.assertFalse((self.results / "eval").exists())                       # refused before writing


class Fresh(Case):
    def test_a_real_model_needs_both_switches_and_is_told_the_expected_spend(self):
        self.save_real()
        calls = len(self.transport.calls)
        for options in ({}, {"real_api": True}, {"max_usd": 5.0}, {"real_api": True, "max_usd": 0}):
            with self.assertRaisesRegex(E.Refused, r"needs REAL_API=1 and\s+MAX_USD\. The saved answers cost \$0\.00"):
                self.evaluate(fresh=True, **options)
        with self.assertRaisesRegex(E.Refused, "the judge"):
            self.evaluate(fresh=True, judge_model="gpt-5.4-mini-2026-03-17")
        self.assertEqual(len(self.transport.calls), calls)
        self.assertFalse((self.results / "eval-fresh").exists())

    def test_stand_ins_can_be_regenerated_without_any_switch(self):
        self.save_stand_in()
        before = self.snapshot("standin")
        manifest = self.evaluate(fresh=True)
        self.assertEqual((manifest["mode"], manifest["complete"], manifest["stand_in"]), ("fresh", True, True))
        block = manifest["arms"]["standin"]
        self.assertEqual((block["run"]["model_calls"], block["run"]["replies_from_disk"], block["run"]["paid_usd"]), (3, 0, 0.0))
        self.assertNotIn("matches_saved_answers", block)
        self.assertNotIn("reproduced_saved_answers", manifest)
        self.assertEqual(self.snapshot("standin"), before)

    def test_fresh_makes_every_response_again_in_its_own_place(self):
        """Through a fake client only. The saved run, its answers and its cache are left exactly as they were."""
        self.save_real()
        before = self.snapshot("hybrid")
        cache_before = sorted(str(p) for p in (self.root / ".cache").rglob("*.json"))
        fresh = Transport(citations=["P2"], answer="A regenerated answer.", input_tokens=2000, output_tokens=200)
        with self.fake_api(fresh):
            manifest = self.evaluate(fresh=True, real_api=True, max_usd=1.0)
        block = manifest["arms"]["hybrid"]
        self.assertEqual((len(fresh.calls), block["run"]["model_calls"], block["run"]["replies_from_disk"]), (3, 3, 0))
        self.assertEqual(manifest["this_run"]["paid_usd"], 0.0009)                # three answers at $0.0003
        self.assertEqual((manifest["this_run"]["max_usd"], manifest["measured"]["answers_cost_usd"]), (1.0, 0.0009))
        self.assertIn("the responses this run made", manifest["measured"]["what"])
        self.assertEqual(block["saved"]["measured"]["cost_usd"], 0.00045)         # what the saved run had cost, kept beside it
        out = self.results / "eval-fresh" / "dev"
        runs = [p for p in out.iterdir()]
        self.assertEqual(len(runs), 1)
        produced = [json.loads(line) for line in (runs[0] / "run" / "results" / FM / "hybrid" / "answers.jsonl").read_text().split("\n") if line]
        self.assertTrue(all(r["answer"] == "A regenerated answer." for r in produced))
        self.assertTrue((runs[0] / "cache" / "generation" / FM).is_dir())         # its own cache
        self.assertEqual(self.snapshot("hybrid"), before)
        self.assertEqual(sorted(str(p) for p in (self.root / ".cache").rglob("*.json")), cache_before)
        self.assertTrue(self.evaluate()["reproduced_saved_answers"])              # make eval still reproduces the saved run

    def test_the_cap_covers_the_whole_run_and_stops_it(self):
        self.save_real()
        self.save_real(arm="hybrid_no_walk")
        fresh = Transport(input_tokens=1000, output_tokens=100)
        with self.fake_api(fresh):
            manifest = self.evaluate(fresh=True, real_api=True, max_usd=0.005)    # the worst case of one call is about $0.0045
        self.assertIn("spending cap reached", manifest["stopped"])
        self.assertFalse(manifest["complete"])
        self.assertLessEqual(manifest["this_run"]["paid_usd"], 0.005)
        self.assertEqual(list(manifest["arms"]), ["hybrid"])                      # it stopped before the second arm
        self.assertLess(len(fresh.calls), 6)


class Judge(Case):
    """The judge is replayed from its saved verdicts. Here it is the offline stand-in (an exact match with the reference)."""

    def setUp(self):
        super().setUp()
        self.save_stand_in()
        answer = json.loads((self.results / "standin" / "answers.jsonl").read_text().split("\n")[0])["answer"]
        self.source = self.root / "source.parquet"
        ids = DEV + REPORTED
        pq.write_table(pa.table({"id": ids, "question": [QUESTIONS[q] for q in ids],
                                 "answer": [answer] + ["A reference nothing matches."] * (len(ids) - 1)}), self.source)
        self.private = self.root / "private"

    def judged(self, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.evaluate(judge_model="offline", judge_source=self.source, judge_private=self.private, **options)

    def test_answers_are_judged_and_scored(self):
        manifest = self.judged()
        self.assertEqual((manifest["judge"]["model"], manifest["judge"]["status"]), ("offline", "replayed from saved verdicts"))
        self.assertEqual((manifest["judge"]["measured"]["cost_usd"], manifest["judge"]["seed"]), (0.0, 20261213))
        self.assertEqual(manifest["models"]["judge"], "offline")
        self.assertRegex(manifest["prompts"]["judge"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(manifest["stand_in"] and manifest["complete"])
        scores = json.loads((self.results / "eval" / "dev" / "scores.json").read_text())
        metrics = scores["arms"]["standin"]["overall"]["metrics"]
        self.assertAlmostEqual(metrics["answer_correct"]["mean"], 1 / 3, places=5)   # the one answer that equals its reference
        failures = scores["arms"]["standin"]["failures"]["answers"]
        self.assertEqual((failures["questions"], failures["failed"]), (3, 2))
        self.assertEqual(manifest["measured"]["judge_cost_usd"], 0.0)

    def test_subscription_manifest_on_cache_only_replay(self):
        from decimal import Decimal

        verdict = json.dumps({"label": "Correct", "score": 10, "reason": "Synthetic."})
        model = "gpt-5.6-luna"
        with mock.patch.dict(os.environ, {"CROSSHOLD_JUDGE_TRANSPORT": "codex"}):
            with mock.patch("codex_judge.Codex.reply", return_value=(verdict, 42, 7, Decimal(0))):
                E.judge_step("dev", ["standin"], self.results, self.root / "datasets" / FM / "frozen",
                             model, self.private, live=True, cap=Decimal("0.01"), source=self.source)
            with mock.patch("codex_judge.Codex.reply", side_effect=AssertionError("unexpected live request")):
                manifest = self.evaluate(judge_model=model, judge_source=self.source, judge_private=self.private)
        self.assertTrue(manifest["complete"])
        self.assertEqual(manifest["judge"]["transport"], "codex")
        self.assertEqual(manifest["judge"]["billing"], "subscription")
        self.assertEqual(manifest["judge"]["model"], model)
        self.assertEqual(manifest["measured"]["judge_cost_usd"], 0)

    def test_without_a_judge_model_answers_are_not_judged(self):
        manifest = self.evaluate()
        self.assertTrue(manifest["judge"]["status"].startswith("not asked for"))
        self.assertIsNone(manifest["models"]["judge"])
        self.assertIsNone(manifest["measured"]["judge_cost_usd"])
        scores = json.loads((self.results / "eval" / "dev" / "scores.json").read_text())
        self.assertNotIn("answer_correct", scores["arms"]["standin"]["overall"]["metrics"])

    def test_a_real_judge_is_replayed_only(self):
        """A real judge model with nothing saved fails cleanly: a replay cannot call it."""
        with mock.patch.dict(os.environ, {}, clear=False), contextlib.redirect_stdout(io.StringIO()):
            manifest = self.evaluate(judge_model="gpt-5.4-mini-2026-03-17", judge_source=self.source, judge_private=self.private)
        self.assertIn("Cache miss", manifest["judge"]["status"])
        self.assertFalse(manifest["complete"])
        self.assertEqual(manifest["replay"]["paid_usd"], 0.0)


class CommandLine(Case):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = E.main([*args, "--root", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_default_covers_the_reported_splits_only(self):
        self.save_stand_in()                                                     # a tuning run: not what `make eval` reports
        code, _, err = self.call()
        self.assertEqual(code, 2)
        self.assertIn("no saved retrieval or test runs", err)
        self.save_stand_in(split="retrieval", arm="standin_reported")
        code, out, _ = self.call()
        self.assertEqual(code, 0)
        self.assertIn("finmultihopqa retrieval (reported questions): 1 arm(s), replayed from saved responses [stand-in: not a result]", out)
        self.assertNotIn("finmultihopqa dev", out)
        self.assertTrue((self.results / "eval" / "retrieval" / "manifest.json").is_file())

    def test_output_separates_measured_from_replay(self):
        self.save_real()
        code, out, _ = self.call("--split", "dev")
        self.assertEqual(code, 0)
        self.assertIn("hybrid: 3 of 3 answered; reproduced the saved answers byte for byte (0 model calls, 3 replies from disk, 0 not saved)", out)
        self.assertIn("measured (cost and time of the saved responses when they were first made): answers $0.000450", out)
        self.assertIn("replay time, not a measurement: generation", out)
        self.assertIn("0 model calls, $0.0000 paid", out)

    def test_exit_codes(self):
        self.save_real()
        self.assertEqual(self.call("--split", "dev", "--fresh")[0], 2)           # refused: real model, no switches
        self.assertEqual(self.call("--split", "dev", "--arms", "vector")[0], 2)
        shutil.rmtree(self.root / ".cache" / "generation")
        self.assertEqual(self.call("--split", "dev")[0], 1)                      # could not reproduce


if __name__ == "__main__":
    unittest.main()
