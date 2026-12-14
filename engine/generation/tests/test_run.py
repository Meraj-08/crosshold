"""Tests for the runner: answers.jsonl, the manifest, resume, replay, the spending cap and the refusals.
Run from the repository root: uv run python -m unittest discover -s engine/generation -t .
"""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from engine.generation import run as R
from engine.generation import standin
from engine.generation.context import SYSTEM_PROMPT, build_context, prompt_checksum
from engine.generation.generate import PROMPT_OVERHEAD_TOKENS, cost_usd
from engine.generation.tests.support import (CORPUS, DEV, FM, IDS, PASSAGES, PRICED_MODEL, QUESTIONS, REPORTED, SECRET,
                                             CountingRetrieve, Transport, build_root, claude_calls, fake_claude, fake_client,
                                             forbidden_opens, opened, register_retrieve)

REPO = Path(__file__).resolve().parents[3]


class Runner(unittest.TestCase):
    def setUp(self):
        self.root = build_root(Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.root)
        for patcher in (mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("a test tried to build the real API client")),
                        mock.patch.dict(os.environ, {"CROSSHOLD_ROOT": str(self.root)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.out = self.root / "results" / FM

    def run_arm(self, arm="standin", split="dev", **options):
        return R.run(split=split, arm=arm, root=self.root, log=lambda line: None, **options)

    def answers(self, arm="standin"):
        return [json.loads(line) for line in (self.out / arm / "answers.jsonl").read_text().split("\n") if line]

    def with_model(self, transport, retrieve=None, **options):
        """Run a priced model whose calls go to `transport`, as the real client would be used."""
        spec = register_retrieve("counting", retrieve or CountingRetrieve())
        with mock.patch.object(R, "api_client", lambda model, cache_dir, **o: fake_client(cache_dir, transport, model=model, **o)):
            return self.run_arm(arm="hybrid", retrieve=spec, model=PRICED_MODEL, allow_api_calls=True, **options)


class OfflineRun(Runner):
    def test_answers_and_manifest(self):
        manifest = self.run_arm()
        records = self.answers()
        self.assertEqual([r["question_id"] for r in records], DEV)                 # split order
        self.assertTrue(all(r["arm"] == "standin" and r["dataset"] == FM and r["answer"].startswith("[stand-in]") for r in records))
        self.assertTrue(all(set(r["citations"]) <= set(r["passage_ids"]) <= set(CORPUS) for r in records))
        self.assertEqual({k: manifest[k] for k in ("dataset", "split", "arm", "model", "retrieve", "stand_in", "context_budget", "top_k",
                                                   "prompt_sha256", "complete", "stopped", "runs")},
                         {"dataset": FM, "split": "dev", "arm": "standin", "model": "stand-in", "retrieve": R.STAND_IN_RETRIEVE,
                          "stand_in": True, "context_budget": 6000, "top_k": 10, "prompt_sha256": prompt_checksum(),
                          "complete": True, "stopped": None, "runs": 1})
        self.assertEqual(manifest["counts"], {"questions": 3, "answered": 3, "failed": 0, "remaining": 0, "invalid_citations_dropped": 0})
        self.assertEqual(manifest["usage"]["input_tokens"], sum(r["input_tokens"] for r in records))
        self.assertEqual(manifest["this_run"]["model_calls"], 3)
        self.assertEqual(json.loads((self.out / "standin" / "manifest.json").read_text()), manifest)
        self.assertFalse((self.out / "standin" / "failures.jsonl").exists())

    def test_manifest_names_its_inputs_by_relative_path_and_checksum(self):
        inputs = self.run_arm()["inputs"]
        self.assertEqual({k: v["path"] for k, v in inputs.items()},
                         {"ids": f"datasets/{FM}/frozen/dev_ids.json", "questions": f"data/{FM}/questions.jsonl", "corpus": f"data/{FM}/corpus.jsonl"})
        self.assertEqual(inputs["corpus"]["sha256"], R.sha256(self.root / "data" / FM / "corpus.jsonl"))
        self.assertNotIn(str(self.root), (self.out / "standin" / "manifest.json").read_text())

    def test_manifest_records_the_engine_commit(self):
        manifest = self.run_arm()
        commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(manifest["engine_commits"], [commit])
        self.assertIsInstance(manifest["engine_dirty"], bool)

    def test_stand_in_retrieve_is_contract_shaped_and_deterministic(self):
        result = standin.retrieve("What does GM say about joint ventures?", FM, 3, 6000)
        self.assertEqual(list(result), ["passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"])
        self.assertEqual(result["passage_ids"], [IDS[3], IDS[4], IDS[2]])           # two shared words each, so id order; then one
        self.assertEqual(result["passages"], [CORPUS[i]["text"] for i in result["passage_ids"]])
        self.assertEqual(result, standin.retrieve("What does GM say about joint ventures?", FM, 3, 6000))
        self.assertTrue(standin.retrieve.stand_in)

    def test_the_gold_and_the_reference_answers_are_never_opened(self):
        mark = len(opened)
        self.run_arm()
        self.with_model(Transport(), max_usd=1.0)
        self.assertGreater(len(opened), mark)                                       # the log does see this run's files
        self.assertEqual(forbidden_opens(mark), [])
        for arm in ("standin", "hybrid"):
            for path in (self.out / arm).iterdir():
                self.assertNotIn(SECRET, path.read_text())

    def test_the_scorer_accepts_the_output(self):
        self.run_arm()
        scored = subprocess.run([sys.executable, str(REPO / "evaluation" / FM / "score.py"), "--split", "dev", "standin",
                                 "--results-dir", str(self.out), "--frozen-dir", str(self.root / "datasets" / FM / "frozen")],
                                capture_output=True, text=True)
        self.assertEqual(scored.returncode, 0, scored.stderr)
        self.assertIn("standin: 3 of 3 questions answered", scored.stdout)
        reported = subprocess.run([sys.executable, str(REPO / "evaluation" / FM / "score.py"), "--split", "retrieval", "standin",
                                   "--results-dir", str(self.out), "--frozen-dir", str(self.root / "datasets" / FM / "frozen")],
                                  capture_output=True, text=True)
        self.assertEqual(reported.returncode, 2)                                    # tuning answers are not a reported score


class LineBreaks(Runner):
    """Passages and questions may hold U+2028, U+2029, U+0085 or a form feed unescaped. Only a newline ends a record."""

    ODD = "\u2028 line separator, \u2029 paragraph separator, \x85 next line, \x0c form feed"

    def setUp(self):
        super().setUp()
        raw = lambda records: "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        self.passages = [{**p, "text": f"{p['text']} {self.ODD}"} for p in PASSAGES]
        self.questions = {q: f"{t} {self.ODD}" for q, t in QUESTIONS.items()}
        (self.root / "data" / FM / "corpus.jsonl").write_text(raw(self.passages))
        (self.root / "data" / FM / "questions.jsonl").write_text(raw({"question_id": q, "question": t} for q, t in self.questions.items()))
        for name in ("corpus.jsonl", "questions.jsonl"):
            text = (self.root / "data" / FM / name).read_text()
            self.assertGreater(len(text.splitlines()), text.count("\n"))   # splitlines() would cut these records

    def test_the_model_reads_whole_passages_and_the_whole_question(self):
        transport = Transport()
        manifest = self.with_model(transport, max_usd=1.0)
        self.assertEqual((manifest["counts"]["answered"], manifest["complete"]), (3, True))
        expected, _ = build_context(self.questions[DEV[0]], self.passages, 6000)
        self.assertEqual(transport.calls[0], expected)
        self.assertEqual(transport.calls[0].count(self.ODD.strip()), len(PASSAGES) + 1)

    def test_the_stand_in_path_and_a_resume_cope_too(self):
        self.assertEqual(self.run_arm(limit=1)["counts"]["answered"], 1)
        path = self.out / "standin" / "answers.jsonl"
        kept = [json.loads(line) for line in path.read_text().split("\n") if line]
        path.write_text("".join(json.dumps({**r, "explanation": self.ODD}, ensure_ascii=False) + "\n" for r in kept))   # as another writer might
        manifest = self.run_arm()
        self.assertEqual((manifest["counts"]["answered"], manifest["this_run"]["model_calls"]), (3, 2))
        self.assertEqual([r["question_id"] for r in self.answers()], DEV)
        self.assertEqual(self.answers()[0]["explanation"], self.ODD)


class Resume(Runner):
    def test_continues_without_asking_again(self):
        first = self.run_arm(limit=2)
        self.assertEqual((first["counts"]["answered"], first["counts"]["remaining"], first["complete"]), (2, 1, False))
        second = self.run_arm()
        self.assertEqual((second["this_run"]["model_calls"], second["counts"]["answered"], second["complete"], second["runs"]), (1, 3, True, 2))
        self.assertEqual([r["question_id"] for r in self.answers()], DEV)
        third = self.run_arm()
        self.assertEqual((third["this_run"]["model_calls"], third["this_run"]["replies_from_disk"]), (0, 0))   # nothing left to do

    def test_a_line_torn_by_an_interruption_is_dropped_and_asked_again(self):
        self.run_arm(limit=2)
        path = self.out / "standin" / "answers.jsonl"
        path.write_text(path.read_text() + '{"question_id": "' + DEV[2] + '", "arm": "stan')
        manifest = self.run_arm()
        self.assertEqual((manifest["counts"]["answered"], [r["question_id"] for r in self.answers()]), (3, DEV))

    def test_a_rerun_from_saved_replies_gives_the_same_bytes_and_asks_nothing(self):
        retrieve, transport = CountingRetrieve(), Transport(citations=["P2"])
        self.with_model(transport, retrieve, max_usd=1.0)
        first = (self.out / "hybrid" / "answers.jsonl").read_bytes()
        shutil.rmtree(self.out / "hybrid")
        manifest = self.run_arm(arm="hybrid", retrieve="crosshold_test_retrievers:counting", model=PRICED_MODEL)   # replay: no API flag
        self.assertEqual((self.out / "hybrid" / "answers.jsonl").read_bytes(), first)
        self.assertEqual((len(transport.calls), len(retrieve.calls)), (3, 3))        # neither the model nor the retriever ran again
        self.assertEqual(manifest["this_run"], {"mode": "replay", "replies_from_disk": 3, "model_calls": 0, "not_cached": 0,
                                                "paid_usd": 0.0, "max_usd": None})

    def test_replay_skips_what_has_no_saved_reply(self):
        spec = register_retrieve("counting", CountingRetrieve())
        manifest = self.run_arm(arm="hybrid", retrieve=spec, model=PRICED_MODEL)
        self.assertEqual((manifest["counts"]["answered"], manifest["this_run"]["not_cached"], manifest["complete"]), (0, 3, False))
        self.assertEqual(self.answers("hybrid"), [])

    def test_fresh_ignores_saved_replies_and_retrievals(self):
        retrieve, transport = CountingRetrieve(), Transport()
        self.with_model(transport, retrieve, max_usd=1.0)
        shutil.rmtree(self.out / "hybrid")
        self.with_model(transport, retrieve, max_usd=1.0, fresh=True)
        self.assertEqual((len(transport.calls), len(retrieve.calls)), (6, 6))

    def test_failed_questions_are_listed_and_not_retried_until_asked(self):
        transport = Transport(fail_on="Question: What does GM say")
        manifest = self.with_model(transport, max_usd=1.0)
        self.assertEqual(manifest["counts"], {"questions": 3, "answered": 2, "failed": 1, "remaining": 0, "invalid_citations_dropped": 0})
        failures = [json.loads(line) for line in (self.out / "hybrid" / "failures.jsonl").read_text().splitlines()]
        self.assertEqual([(f["question_id"], "cut off" in f["error"]) for f in failures], [(DEV[1], True)])
        self.assertEqual(self.with_model(transport, max_usd=1.0)["this_run"]["model_calls"], 0)
        transport.fail_on = None
        retried = self.with_model(transport, max_usd=1.0, retry_failed=True)
        self.assertEqual((retried["counts"]["answered"], retried["counts"]["failed"], retried["complete"]), (3, 0, True))
        self.assertEqual([r["question_id"] for r in self.answers("hybrid")], DEV)   # back in split order
        self.assertFalse((self.out / "hybrid" / "failures.jsonl").exists())

    def test_dropped_citations_are_counted_across_runs(self):
        transport = Transport(citations=["P1", "P99"])
        self.with_model(transport, max_usd=1.0, limit=2)
        manifest = self.with_model(transport, max_usd=1.0)
        self.assertEqual(manifest["counts"]["invalid_citations_dropped"], 3)
        self.assertTrue(all(r["citations"] == [IDS[0]] for r in self.answers("hybrid")))


class Spending(Runner):
    def worst_case(self, question_id=DEV[0]):
        """What one call for this question reserves: a token per byte of prompt plus an allowance, and a full reply."""
        user, _ = build_context(QUESTIONS[question_id], PASSAGES, 6000)
        return cost_usd(PRICED_MODEL, len((SYSTEM_PROMPT + user).encode()) + PROMPT_OVERHEAD_TOKENS, 8000)

    def test_a_real_arm_keeps_its_name_and_its_cost(self):
        manifest = self.with_model(Transport(input_tokens=1000, output_tokens=100), max_usd=1.0)
        self.assertEqual((manifest["stand_in"], manifest["model"], manifest["this_run"]["mode"]), (False, PRICED_MODEL, "api"))
        self.assertEqual((manifest["usage"]["cost_usd"], manifest["this_run"]["paid_usd"], manifest["this_run"]["max_usd"]), (0.00045, 0.00045, 1.0))
        self.assertTrue(all(r["arm"] == "hybrid" and r["cost_usd"] == 0.00015 for r in self.answers("hybrid")))

    def test_the_cap_stops_the_run_and_a_higher_cap_continues_it(self):
        transport = Transport(input_tokens=1000, output_tokens=100)
        cap = self.worst_case() + 0.0001          # room for the first call, but not for a second after it cost $0.00015
        stopped = self.with_model(transport, max_usd=cap, concurrency=1)
        self.assertEqual((stopped["counts"]["answered"], stopped["complete"]), (1, False))
        self.assertIn("spending cap reached", stopped["stopped"])
        self.assertLessEqual(stopped["this_run"]["paid_usd"], cap)
        self.assertEqual(len(transport.calls), 1)
        done = self.with_model(transport, max_usd=1.0, concurrency=1)
        self.assertEqual((done["counts"]["answered"], done["complete"], done["stopped"], len(transport.calls)), (3, True, None, 3))

    def test_calls_in_flight_cannot_pass_the_cap_together(self):
        transport = Transport(input_tokens=1000, output_tokens=100)
        cap = self.worst_case() * 1.5             # one worst case fits; two at once do not
        stopped = self.with_model(transport, max_usd=cap, concurrency=3)
        self.assertEqual((len(transport.calls), stopped["counts"]["answered"]), (1, 1))
        sequential = Transport(input_tokens=1000, output_tokens=100)
        shutil.rmtree(self.out / "hybrid")
        shutil.rmtree(self.root / ".cache")
        done = self.with_model(sequential, max_usd=cap, concurrency=1)   # the same cap is enough one call at a time
        self.assertEqual((len(sequential.calls), done["complete"]), (3, True))


class Refusals(Runner):
    def refused(self, pattern, **options):
        with self.assertRaisesRegex(R.Refused, pattern):
            self.run_arm(**options)

    def test_a_stand_in_cannot_use_a_real_arm_name(self):
        for arm in ("hybrid", "vector", "selfgraph_stock"):
            self.refused("uses a stand-in \\(model\\)", arm=arm)
        self.refused("uses a stand-in \\(retrieve function\\)", arm="hybrid", model=PRICED_MODEL)
        self.assertFalse(self.out.exists())
        self.run_arm(arm="standin_smoke")

    def test_api_calls_need_a_cap(self):
        spec = register_retrieve("counting", CountingRetrieve())
        self.refused("needs --max-usd", arm="hybrid", retrieve=spec, model=PRICED_MODEL, allow_api_calls=True)
        self.refused("needs --max-usd", arm="hybrid", retrieve=spec, model=PRICED_MODEL, allow_api_calls=True, max_usd=0)

    def test_settings_cannot_change_under_an_existing_run(self):
        self.run_arm(limit=1)
        self.refused("different context_budget", context_budget=3000)
        self.refused("different top_k", top_k=5)
        self.refused("different split", split="retrieval")
        (self.root / "data" / FM / "corpus.jsonl").write_text((self.root / "data" / FM / "corpus.jsonl").read_text() + "\n")
        self.refused("different inputs")

    def test_a_changed_prompt_cannot_continue_a_run(self):
        self.run_arm(limit=1)
        with mock.patch("engine.generation.run.prompt_checksum", return_value="0" * 64):
            self.refused("different prompt_sha256")

    def test_inputs_must_be_there(self):
        self.refused("--split must be one of", split="all")
        self.refused("lower-case letters", arm="Stand In")
        self.refused("not an importable module:function", retrieve="no_such_module:retrieve")
        (self.root / "data" / FM / "questions.jsonl").write_text(json.dumps({"question_id": DEV[0], "question": "Only one."}) + "\n")
        self.refused("2 dev questions have no text")
        (self.root / "data" / FM / "questions.jsonl").unlink()
        self.refused("missing data/finmultihopqa/questions.jsonl: run `make questions`")

    def test_answers_of_another_population_or_arm_are_not_continued(self):
        self.run_arm(limit=1)
        path = self.out / "standin" / "answers.jsonl"
        original = path.read_text()
        path.write_text(original + json.dumps({"question_id": REPORTED[0], "arm": "standin"}) + "\n")
        self.refused("not a dev answer of standin")
        path.write_text(original)
        (self.out / "standin" / "manifest.json").unlink()
        self.refused("without a manifest")


class ClaudeCode(Runner):
    """Answers through `claude -p` (a fake claude executable). The API client cannot be built (see Runner)."""

    def setUp(self):
        super().setUp()
        self.bin = self.root / "bin"
        patcher = mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(self.bin)), "CROSSHOLD_CLAUDE_RETRIES": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cc(self, arm="hybrid", **options):
        options = {"transport": "claude-code", "allow_api_calls": True, "max_usd": 1.0, **options}
        return self.run_arm(arm=arm, retrieve=register_retrieve("counting", CountingRetrieve()), model=PRICED_MODEL, **options)

    def test_answers_manifest_and_usage_name_the_transport(self):
        manifest = self.run_cc(concurrency=8)
        self.assertEqual((manifest["transport"], manifest["model"], manifest["this_run"]["mode"], manifest["complete"]),
                         ("claude-code", PRICED_MODEL, "claude-code", True))
        self.assertIn("not comparable", manifest["transport_note"])
        self.assertIn("not charges", manifest["transport_note"])
        self.assertTrue(all((r["model"], r["transport"], r["input_tokens"]) == (PRICED_MODEL, "claude-code", 2500) for r in self.answers("hybrid")))
        rows = [json.loads(line) for line in (self.root / ".cache" / "generation" / FM / "usage.jsonl").read_text().splitlines()]
        self.assertEqual({(r["transport"], r["model"]) for r in rows}, {("claude-code", PRICED_MODEL)})
        self.assertEqual(len(claude_calls(self.bin)), 3)
        self.assertEqual((self.run_arm()["transport"], "transport_note" in self.run_arm()), ("stand-in", False))

    def test_selected_by_the_environment_and_never_by_extraction_s_variable(self):
        with mock.patch.dict(os.environ, {"CROSSHOLD_ANSWER_TRANSPORT": "claude-code"}):
            self.assertEqual(self.run_cc(transport=None, limit=1)["transport"], "claude-code")
        with mock.patch.dict(os.environ, {"CROSSHOLD_LLM_TRANSPORT": "claude-code"}):
            for transport in ("api", "claude-code"):
                with self.assertRaisesRegex(R.Refused, "extraction only.*CROSSHOLD_ANSWER_TRANSPORT"):
                    self.run_cc(arm=f"other_{transport.replace('-', '_')}", split="retrieval", transport=transport)
        with self.assertRaisesRegex(R.Refused, "use api or claude-code"):
            self.run_cc(transport="codex")
        self.assertEqual(self.run_arm(transport="claude-code")["transport"], "stand-in")    # the stand-in model asks nobody

    def test_without_permission_it_replays_claude_code_replies_only(self):
        self.run_cc()
        shutil.rmtree(self.out / "hybrid")
        replayed = self.run_cc(allow_api_calls=False, max_usd=None)
        self.assertEqual((replayed["this_run"]["mode"], replayed["this_run"]["replies_from_disk"], replayed["complete"]), ("replay", 3, True))
        self.assertEqual(len(claude_calls(self.bin)), 3)
        shutil.rmtree(self.out / "hybrid")
        as_api = self.run_cc(allow_api_calls=False, max_usd=None, transport="api")
        self.assertEqual((as_api["this_run"]["not_cached"], as_api["counts"]["answered"]), (3, 0))
        with self.assertRaisesRegex(R.Refused, "needs --max-usd"):
            self.run_cc(arm="vector", max_usd=None)

    def test_an_arm_does_not_mix_transports_or_models(self):
        self.with_model(Transport(), max_usd=1.0, limit=1)
        with self.assertRaisesRegex(R.Refused, "different transport"):
            self.run_cc()
        manifest = json.loads((self.out / "hybrid" / "manifest.json").read_text())
        del manifest["transport"]                         # written before transports were recorded: the API
        (self.out / "hybrid" / "manifest.json").write_text(json.dumps(manifest))
        self.assertEqual(self.with_model(Transport(), max_usd=1.0)["transport"], "api")
        shutil.rmtree(self.out / "hybrid")
        self.run_cc(limit=1)
        path = self.out / "hybrid" / "answers.jsonl"
        path.write_text(path.read_text().replace('"transport": "claude-code"', '"transport": "api"'))
        with self.assertRaisesRegex(R.Refused, "made with .* via api, not .* via claude-code"):
            self.run_cc()

    def test_every_real_arm_of_a_split_uses_one_model_and_one_transport(self):
        self.with_model(Transport(), max_usd=1.0)         # hybrid, through the API
        with self.assertRaisesRegex(R.Refused, "arm 'hybrid' answered finmultihopqa dev with claude-haiku-5-5 via api"):
            self.run_cc(arm="vector")
        with self.assertRaisesRegex(R.Refused, "arm 'hybrid'"):
            self.run_arm(arm="vector", retrieve=register_retrieve("counting", CountingRetrieve()), model="claude-opus-5-5")
        self.assertFalse((self.out / "vector").exists())
        self.assertEqual(self.run_cc(arm="vector_filtered", split="retrieval")["complete"], True)   # another split is another population
        self.run_arm(arm="standin")                        # stand-ins are exempt, both ways
        shutil.rmtree(self.out / "hybrid")
        self.assertEqual(self.run_cc(arm="vector")["complete"], True)

    def test_a_throttled_question_is_listed_and_asked_again_by_the_next_run(self):
        fake_claude(self.bin, fail_on="Question: What does GM say")
        manifest = self.run_cc(concurrency=8)
        self.assertEqual((manifest["counts"]["answered"], manifest["counts"]["failed"], manifest["stopped"]), (2, 1, None))
        [failure] = [json.loads(line) for line in (self.out / "hybrid" / "failures.jsonl").read_text().splitlines()]
        self.assertEqual((failure["question_id"], failure["transient"], "429" in failure["error"]), (DEV[1], True, True))
        fake_claude(self.bin)
        again = self.run_cc()
        self.assertEqual((again["this_run"]["model_calls"], again["complete"]), (1, True))
        self.assertFalse((self.out / "hybrid" / "failures.jsonl").exists())

    def test_other_failures_wait_for_retry_failed(self):
        fake_claude(self.bin, fail_on="Question: What does GM say", error="schema says no")
        self.run_cc()
        [failure] = [json.loads(line) for line in (self.out / "hybrid" / "failures.jsonl").read_text().splitlines()]
        self.assertNotIn("transient", failure)
        fake_claude(self.bin)
        self.assertEqual(self.run_cc()["this_run"]["model_calls"], 0)
        self.assertEqual(self.run_cc(retry_failed=True)["complete"], True)

    def test_a_usage_limit_stops_the_run(self):
        fake_claude(self.bin, fail_on="Question:", error="Claude AI usage limit reached. Your limit will reset at 5pm")
        manifest = self.run_cc(concurrency=1)
        self.assertIn("usage limit", manifest["stopped"])
        self.assertEqual((len(claude_calls(self.bin)), manifest["counts"]["failed"], manifest["counts"]["remaining"]), (1, 1, 2))
        fake_claude(self.bin)
        self.assertEqual(self.run_cc()["complete"], True)


class CommandLine(Runner):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = R.main([*args, "--root", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_offline_by_default(self):
        code, out, _ = self.call("--split", "dev", "--arm", "standin")
        self.assertEqual(code, 0)
        self.assertIn("answered 3 of 3", out)
        self.assertIn("paid $0.0000", out)

    def test_exit_codes(self):
        self.assertEqual(self.call("--split", "dev", "--arm", "hybrid")[0], 2)                      # refused
        spec = register_retrieve("counting", CountingRetrieve())
        code, out, _ = self.call("--split", "dev", "--arm", "hybrid", "--retrieve", spec, "--model", PRICED_MODEL)
        self.assertEqual(code, 1)                                                                # nothing saved to replay
        self.assertIn("no API call is made without --allow-api-calls", out)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            R.main(["--arm", "standin"])                                                         # the split has no default

    def test_transport_flags(self):
        spec = register_retrieve("counting", CountingRetrieve())
        code, _, err = self.call("--split", "dev", "--arm", "hybrid", "--retrieve", spec, "--model", PRICED_MODEL,
                                 "--transport", "claude-code", "--allow-model-calls")
        self.assertEqual((code, "needs --max-usd" in err), (2, True))                          # the alias is the same permission
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            R.main(["--split", "dev", "--arm", "standin", "--transport", "codex"])


if __name__ == "__main__":
    unittest.main()
