"""Tests for run manifests (engine/manifest.py), the generation run's manifest and make ingest.
Run from the repository root: uv run python -m unittest discover -s engine/tests -t .
No network: building the Anthropic SDK client fails the test, and a real ingest is only ever started through a fake runner.
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from engine import ingest as I
from engine import manifest as M
from engine.extraction import extractor
from engine.generation import run as R
from engine.generation.context import SYSTEM_PROMPT, prompt_checksum
from engine.generation.tests.support import DEV, FM, IDS, PRICED_MODEL, Transport, build_root, fake_client, forbidden_opens, opened
from engine.hybrid.vector_arms import make_vector_retriever

REPO = Path(__file__).resolve().parents[2]


class Case(unittest.TestCase):
    def setUp(self):
        self.root = build_root(Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.root)
        for patcher in (mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("a test tried to build the real API client")),
                        mock.patch.dict(os.environ, {"CROSSHOLD_ROOT": str(self.root)})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.corpus = self.root / "data" / FM / "corpus.jsonl"
        self.frozen = self.root / "datasets" / FM / "frozen"

    def freeze(self):
        """Give the made-up root the frozen manifest a real slice has."""
        (self.frozen / "manifest.json").write_text(json.dumps({"corpus_sha256": M.sha256(self.corpus), "passages": 6}))


class Blocks(Case):
    def test_files_are_named_relative_to_the_root_with_their_checksum(self):
        record = M.file_record(self.corpus, self.root)
        self.assertEqual(record, {"path": f"data/{FM}/corpus.jsonl", "sha256": hashlib.sha256(self.corpus.read_bytes()).hexdigest()})
        self.assertIsNone(M.file_record(self.root / "nothing.json", self.root))

    def test_no_path_is_ever_absolute(self):
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere)
        (elsewhere / "a" / "b").mkdir(parents=True)
        (elsewhere / "a" / "b" / "c.json").write_text("{}")
        for path in (self.corpus, REPO / "uv.lock", elsewhere / "a" / "b" / "c.json"):
            shown = M.portable(path, self.root)
            self.assertFalse(Path(shown).is_absolute(), shown)
            self.assertNotIn(str(Path.home()), shown)
        self.assertEqual((M.portable(REPO / "uv.lock", self.root), M.portable(elsewhere / "a" / "b" / "c.json", self.root)), ("uv.lock", "a/b/c.json"))

    def test_frozen_id_files_without_the_gold(self):
        self.freeze()
        frozen = M.frozen_files(self.root, FM)
        self.assertEqual(sorted(frozen), ["companies.json", "dev_ids.json", "manifest.json", "retrieval_ids.json", "test_ids.json"])
        self.assertEqual(frozen["dev_ids.json"], M.file_record(self.frozen / "dev_ids.json", self.root))
        self.assertTrue((self.frozen / "gold_passages.json").is_file())     # it is there, and it is not listed or opened
        mark = len(opened)
        M.frozen_files(self.root, FM)
        self.assertEqual(forbidden_opens(mark), [])

    def test_engine_and_environment(self):
        commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        state = M.engine_state()
        self.assertEqual(state["commit"], commit)
        self.assertIsInstance(state["dirty"], bool)
        self.assertEqual(M.engine_state(self.root), {"commit": None, "dirty": None})       # not a checkout
        environment = M.environment()
        self.assertEqual(environment["uv_lock_sha256"], M.sha256(REPO / "uv.lock"))
        self.assertEqual({environment["packages"][name] for name in ("pandas", "pyarrow", "numpy")}, {"3.1.2", "26.0.1", "2.5.5"})
        self.assertRegex(environment["python"], r"^3\.\d+\.\d+")

    def test_a_prompt_is_recorded_in_full_with_its_checksum(self):
        record = M.prompt_record({"system": "Answer briefly.", "user_template": "{question}"})
        self.assertEqual((record["system"], record["user_template"]), ("Answer briefly.", "{question}"))
        self.assertEqual(record["sha256"], M.prompt_record({"user_template": "{question}", "system": "Answer briefly."})["sha256"])
        self.assertNotEqual(record["sha256"], M.prompt_record({"system": "Answer at length.", "user_template": "{question}"})["sha256"])
        self.assertEqual(M.prompt_record({"system": "x"}, "abc")["sha256"], "abc")

    def test_write_is_whole_or_absent(self):
        path = self.root / "deep" / "manifest.json"
        M.write(path, {"kind": "test", "n": 1})
        self.assertEqual(json.loads(path.read_text()), {"kind": "test", "n": 1})
        self.assertEqual([p.name for p in path.parent.iterdir()], ["manifest.json"])       # no temporary file left behind


class GenerationManifest(Case):
    def test_every_block_is_there(self):
        self.freeze()
        manifest = R.run(split="dev", arm="standin", root=self.root, log=lambda line: None)
        self.assertEqual(manifest["kind"], "generation")
        self.assertEqual(manifest["engine_commits"], [M.engine_state()["commit"]])
        answer = manifest["prompts"]["answer"]
        self.assertEqual((answer["sha256"], answer["system"]), (prompt_checksum(), SYSTEM_PROMPT))
        self.assertEqual(manifest["prompt_sha256"], answer["sha256"])
        self.assertIn("reply_schema", answer)
        self.assertEqual(manifest["models"], {"answer": "stand-in"})
        self.assertEqual(sorted(manifest["frozen"]), ["companies.json", "dev_ids.json", "manifest.json", "retrieval_ids.json", "test_ids.json"])
        self.assertEqual(sorted(manifest["inputs"]), ["corpus", "ids", "questions"])
        self.assertEqual(manifest["environment"]["packages"]["anthropic"], M.environment()["packages"]["anthropic"])
        self.assertEqual({k: manifest[k] for k in ("split", "context_budget", "top_k", "effort", "max_tokens")},
                         {"split": "dev", "context_budget": 6000, "top_k": 10, "effort": "low", "max_tokens": 8000})
        text = (self.root / "results" / FM / "standin" / "manifest.json").read_text()
        self.assertEqual(json.loads(text), manifest)
        for private in (str(self.root), str(Path.home()), str(REPO)):
            self.assertNotIn(private, text)

    def test_a_retrieve_function_can_state_its_settings(self):
        retrieve = make_vector_retriever("vector", search=lambda query, dataset, k: [(IDS[0], 1.0)], corpus_file=str(self.corpus))
        with mock.patch.object(R, "api_client", lambda model, cache_dir, **o: fake_client(cache_dir, Transport(), model=model, **o)):
            manifest = R.run(split="dev", arm="vector", retrieve=retrieve, model=PRICED_MODEL, allow_api_calls=True, max_usd=1.0,
                             root=self.root, log=lambda line: None)
        self.assertEqual(manifest["retrieve_settings"], {"search": "bound in code", "fetch_k": 50})
        self.assertEqual(manifest["models"], {"answer": PRICED_MODEL})
        self.assertIsNone(R.run(split="dev", arm="standin", root=self.root, log=lambda line: None)["retrieve_settings"])

    def test_a_run_can_be_written_and_cached_beside_a_saved_one(self):
        saved = R.run(split="dev", arm="standin", root=self.root, log=lambda line: None)
        before = {p: p.read_bytes() for p in (self.root / "results" / FM / "standin").iterdir()}
        cache_before = sorted(p.name for p in (self.root / ".cache" / "generation" / FM).rglob("*.json"))
        again = R.run(split="dev", arm="standin", root=self.root, out_root=self.root / "scratch", cache_root=self.root / "scratch-cache",
                      log=lambda line: None)
        self.assertEqual(again["this_run"]["model_calls"], 3)               # its own empty cache: nothing read from the saved one
        self.assertEqual((self.root / "scratch" / "results" / FM / "standin" / "answers.jsonl").read_bytes().count(b"\n"), 3)
        self.assertTrue((self.root / "scratch-cache" / "generation" / FM).is_dir())
        self.assertEqual({p: p.read_bytes() for p in (self.root / "results" / FM / "standin").iterdir()}, before)
        self.assertEqual(sorted(p.name for p in (self.root / ".cache" / "generation" / FM).rglob("*.json")), cache_before)
        self.assertEqual(again["inputs"], saved["inputs"])
        shared = R.run(split="dev", arm="standin", root=self.root, out_root=self.root / "scratch2", log=lambda line: None)
        self.assertEqual((shared["this_run"]["model_calls"], shared["this_run"]["replies_from_disk"]), (0, 3))   # the saved cache, a new place


class Ingest(Case):
    REPORT = {"mode": "stand-in", "model": "stand-in", "priced_as": "claude-sonnet-5-5", "namespace": FM, "cap_usd": 1000.0,
              "stopped_by_cap": False, "splitting": {"max_piece_effective_chars": 6000},
              "completion": {"extraction_complete": True, "passages_complete": 6, "passages_incomplete": [], "pieces_total": 6},
              "graph_namespace_totals": {"nodes_by_type": {"Company": 3}, "edges_by_type": {}, "concept_nodes": 0},
              "usage": {"calls": 6, "cached_calls": 0, "real_calls": 0, "real_spend_usd": 0.0, "simulated_calls": 6,
                        "simulated_cost_usd": 0.12, "input_tokens": 900, "output_tokens": 300,
                        "tokens_source": "stand-in estimate (characters / 4)", "model_seconds": 0.0}}

    def setUp(self):
        super().setUp()
        self.freeze()
        self.commands = []
        # the real vector build embeds the whole repository corpus; these tests cover the graph step and the manifest
        env = mock.patch.dict(os.environ, {"CROSSHOLD_VECTOR_BUILD": "none"})
        env.start()
        self.addCleanup(env.stop)

    def runner(self, report=None, code=0):
        def run(command, **options):
            self.commands.append(command)
            out = Path(command[command.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            (out / "report.json").write_text(json.dumps(report or self.REPORT))
            return subprocess.CompletedProcess(command, code)
        return run

    def ingest(self, **options):
        return I.ingest(FM, root=self.root, runner=options.pop("runner", self.runner()), log=lambda line: None, **options)

    def test_default_is_the_stand_in_and_asks_for_no_api(self):
        manifest = self.ingest()
        command = self.commands[0]
        self.assertIn("--stand-in", command)
        self.assertNotIn("--real-api", command)
        self.assertEqual(command[command.index("--ids") + 1], "all")
        self.assertTrue(command[command.index("--store") + 1].startswith("kuzu:" + str(self.root / ".cache" / "graph")))
        self.assertEqual(command[command.index("--cache-dir") + 1], str(self.root / ".cache" / "extraction" / FM))
        self.assertEqual((manifest["kind"], manifest["mode"], manifest["stand_in"], manifest["complete"]), ("ingest", "stand-in", True, True))

    def test_manifest_blocks(self):
        manifest = self.ingest()
        self.assertEqual(manifest["engine"], M.engine_state())
        self.assertEqual(manifest["inputs"]["corpus"], M.file_record(self.corpus, self.root))
        self.assertIn("manifest.json", manifest["frozen"])
        self.assertNotIn("gold_passages.json", manifest["frozen"])
        prompt = manifest["prompts"]["extraction"]
        self.assertEqual((prompt["version"], prompt["system"]), (extractor.PROMPT_VERSION, extractor.SYSTEM_PROMPT))
        self.assertEqual(manifest["models"], {"extraction": "stand-in", "priced_as": "claude-sonnet-5-5"})
        self.assertEqual(manifest["graph"]["completion"]["passages_complete"], 6)
        self.assertEqual(manifest["vector_index"]["status"], "not built")
        measured = manifest["measured"]
        self.assertEqual((measured["real_spend_usd"], measured["simulated_cost_usd"], measured["model_calls"]), (0.0, 0.12, 6))
        self.assertIn("simulated, not real usage", measured["what"])
        path = self.root / "results" / FM / "ingest" / "stand-in" / "manifest.json"
        self.assertEqual(json.loads(path.read_text()), manifest)
        self.assertNotIn(str(self.root), path.read_text())

    def test_a_real_ingest_needs_both_switches(self):
        for options in ({"real_api": True}, {"real_api": True, "max_usd": 0}):
            with self.assertRaisesRegex(I.Refused, "needs REAL_API=1 and MAX_USD"):
                self.ingest(**options)
        with self.assertRaisesRegex(I.Refused, "only applies to a real ingest"):
            self.ingest(max_usd=5)
        self.assertEqual(self.commands, [])                               # nothing was started

    def test_with_both_switches_the_real_pilot_is_what_would_run(self):
        """Never run for real here: the runner is a fake that records the command."""
        report = {**self.REPORT, "mode": "real-api", "model": "claude-sonnet-5-5",
                  "usage": {**self.REPORT["usage"], "real_calls": 6, "real_spend_usd": 0.31, "simulated_cost_usd": 0.0, "tokens_source": "model usage"}}
        manifest = self.ingest(real_api=True, max_usd=12.5, runner=self.runner(report))
        command = self.commands[0]
        self.assertIn("--real-api", command)
        self.assertNotIn("--stand-in", command)
        self.assertEqual((command[command.index("--max-usd") + 1], command[command.index("--store") + 1]), ("12.5", "hydradb"))
        self.assertEqual((manifest["stand_in"], manifest["measured"]["real_spend_usd"], manifest["settings"]["store"]), (False, 0.31, "hydradb"))
        self.assertTrue((self.root / "results" / FM / "ingest" / "claude-sonnet-5-5" / "manifest.json").is_file())

    def test_it_refuses_a_corpus_the_frozen_slice_does_not_describe(self):
        self.corpus.write_text(self.corpus.read_text() + "\n")
        with self.assertRaisesRegex(I.Refused, "does not match the frozen manifest"):
            self.ingest()
        self.corpus.unlink()
        with self.assertRaisesRegex(I.Refused, "make freeze"):
            self.ingest()
        self.assertEqual(self.commands, [])

    def test_it_does_not_build_over_an_existing_graph(self):
        (self.root / ".cache" / "graph" / f"{FM}-standin.kuzu").mkdir(parents=True)
        with self.assertRaisesRegex(I.Refused, "a graph already exists"):
            self.ingest()

    def test_an_incomplete_build_is_recorded_as_incomplete(self):
        report = {**self.REPORT, "stopped_by_cap": True,
                  "completion": {"extraction_complete": False, "passages_complete": 4, "passages_incomplete": [IDS[0], IDS[1]]}}
        manifest = self.ingest(runner=self.runner(report, code=3))
        self.assertEqual((manifest["complete"], manifest["graph"]["passages_incomplete"], manifest["graph"]["stopped_by_cap"]), (False, 2, True))
        self.assertNotIn(IDS[0], json.dumps(manifest))

    def test_the_vector_index_is_built_through_a_named_entry_point(self):
        import types
        module = types.ModuleType("kamran_index")
        module.build = lambda dataset: {"dataset": dataset, "vectors": 6}
        with mock.patch.dict(sys.modules, {"kamran_index": module}), mock.patch.dict(os.environ, {"CROSSHOLD_VECTOR_BUILD": "kamran_index:build"}):
            vector = self.ingest()["vector_index"]
        self.assertEqual((vector["status"], vector["entry_point"], vector["result"]), ("built", "kamran_index:build", {"dataset": FM, "vectors": 6}))

    def test_a_failed_index_build_is_recorded_and_the_manifest_still_written(self):
        import types
        module = types.ModuleType("kamran_index")
        def build(dataset):
            raise FileNotFoundError(f"missing {self.root}/data/{dataset}/corpus.jsonl")
        module.build = build
        with mock.patch.dict(sys.modules, {"kamran_index": module}), mock.patch.dict(os.environ, {"CROSSHOLD_VECTOR_BUILD": "kamran_index:build"}):
            manifest = self.ingest()
        self.assertEqual(manifest["vector_index"], {"status": "failed", "entry_point": "kamran_index:build",
                                                    "why": f"FileNotFoundError: missing data/{FM}/corpus.jsonl"})
        path = self.root / "results" / FM / "ingest" / "stand-in" / "manifest.json"
        self.assertEqual(json.loads(path.read_text()), manifest)
        self.assertNotIn(str(self.root), path.read_text())

    def test_the_default_index_build_reads_ingests_root(self):
        import engine.vector
        with mock.patch.dict(os.environ), mock.patch.object(engine.vector, "build", return_value={"chunks": 6}) as build:
            del os.environ["CROSSHOLD_VECTOR_BUILD"]
            vector = self.ingest()["vector_index"]
        build.assert_called_once_with(FM, root=self.root)
        self.assertEqual((vector["status"], vector["entry_point"], vector["result"]), ("built", "engine.vector:build", {"chunks": 6}))

    def test_command_line(self):
        with mock.patch.object(I, "ingest", side_effect=I.Refused("needs REAL_API=1 and MAX_USD")):
            self.assertEqual(I.main(["--real-api", "--root", str(self.root)]), 2)
        with mock.patch.object(I, "ingest", return_value={"complete": False}):
            self.assertEqual(I.main(["--root", str(self.root)]), 1)

    def test_a_real_stand_in_build_end_to_end(self):
        """The actual extraction pilot with the stand-in model on the six made-up passages: no fake, no network."""
        manifest = I.ingest(FM, root=self.root, log=lambda line: None)
        self.assertEqual((manifest["complete"], manifest["stand_in"], manifest["mode"]), (True, True, "stand-in"))
        self.assertEqual(manifest["graph"]["completion"]["passages_complete"], 6)
        self.assertEqual(manifest["measured"]["real_spend_usd"], 0.0)
        self.assertTrue((self.root / ".cache" / "graph" / f"{FM}-standin.kuzu").exists())
        self.assertEqual(manifest["graph"]["report"]["path"], f"results/{FM}/ingest/stand-in/extraction/report.json")
        with self.assertRaisesRegex(I.Refused, "a graph already exists"):
            I.ingest(FM, root=self.root, log=lambda line: None)


if __name__ == "__main__":
    unittest.main()
