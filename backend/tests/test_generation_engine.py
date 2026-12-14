"""Tests for the engine that calls a retrieve function plus answer generation, and for how it is selected.
Run from the repository root: uv run python -m unittest discover -s backend -t .
No test touches the network: constructing the Anthropic SDK client fails the test.
"""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.engine import PLACEHOLDER_NOTICE, PlaceholderEngine
from backend.generation_engine import GenerationEngine, from_environment
from backend.store import Store
from engine.generation import run as R
from engine.generation.generate import Budget, replay_client
from engine.generation.tests.support import (CORPUS, DEV, FM, IDS, PRICED_MODEL, QUESTIONS, SECRET, CountingRetrieve, Transport,
                                             build_root, claude_calls, fake_claude, fake_client, forbidden_opens, opened, retrieval)

REPO = Path(__file__).resolve().parents[2]
ANSWER_FIELDS = {"question_id", "dataset", "arm", "answer", "explanation", "citations", "passage_ids", "graph_paths",
                 "cost_usd", "latency_ms", "input_tokens", "output_tokens", "model", "transport"}
PATHS = [[{"from": "DIS", "relation": "Discloses", "to": "Parks", "passage_id": IDS[2]}]]


class Case(unittest.TestCase):
    def setUp(self):
        self.root = build_root(Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.root)
        self.env = {"CROSSHOLD_ROOT": str(self.root)}
        for patcher in (mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("a test tried to build the real API client")),
                        mock.patch.dict(os.environ, self.env)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def app(self, retrieve=None, transport=None, client_for=None, budget=None, model=PRICED_MODEL):
        """The service with real-looking parts: a retrieve function that is not a stand-in and a priced model."""
        self.retrieve, self.transport = retrieve or CountingRetrieve(PATHS), transport or Transport(citations=["P2"])
        client_for = client_for or (lambda dataset: fake_client(self.root / ".cache" / "generation" / dataset, self.transport))
        store = Store(self.root)
        engine = GenerationEngine(store, self.retrieve, client_for, model=model, budget=budget, mode="api")
        return TestClient(create_app(root=self.root, engine=engine))

    def ask(self, client, status=200, **body):
        response = client.post("/ask", json={"dataset": FM, "question": "What changed at Disney?", **body})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()


class VectorHistory(Case):
    def engine(self, history):
        return GenerationEngine(Store(self.root), CountingRetrieve(PATHS),
                                lambda dataset: fake_client(self.root / ".cache" / "generation" / dataset, Transport()),
                                model=PRICED_MODEL, mode="api", history=history)

    def test_a_history_function_serves_history_and_it_is_not_placeholder(self):
        calls = []
        def history(dataset, company, topic, as_of, corpus):
            calls.append((dataset, company, topic, as_of, len(corpus)))
            return [{"fiscal_year": 2023, "filing_type": "10-K", "filing_date": None, "public_as_of": None,
                     "disclosures": [{"passage_id": IDS[0], "summary": "An extract."}]}]
        client = TestClient(create_app(root=self.root, engine=self.engine(history)))
        body = client.get("/history", params={"dataset": FM, "company": "DIS", "topic": "parks"}).json()
        self.assertEqual((body["placeholder"], "notice" in body), (False, False))
        self.assertEqual(body["periods"][0]["disclosures"][0]["summary"], "An extract.")
        self.assertEqual(calls, [(FM, "DIS", "parks", None, len(CORPUS))])
        self.assertEqual(client.get("/health").json()["engine"]["placeholder_routes"], [])

    def test_selected_from_the_environment(self):
        from engine.vector.history import history
        store = Store(self.root)
        engine = from_environment(store, {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_HISTORY": "vector"})
        self.assertIs(engine._real_history, history)
        self.assertIsNone(from_environment(store, {"CROSSHOLD_ENGINE": "generation"})._real_history)
        with self.assertRaises(ValueError):
            from_environment(store, {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_HISTORY": "graph"})


class ArmRouting(Case):
    def test_each_arm_uses_its_own_retriever_and_is_labelled_with_it(self):
        graph_arm, vector_arm = CountingRetrieve(PATHS), CountingRetrieve([])
        engine = GenerationEngine(Store(self.root), CountingRetrieve([]),
                                  lambda dataset: fake_client(self.root / ".cache" / "generation" / dataset, Transport(citations=["P2"])),
                                  model=PRICED_MODEL, mode="api", retrievers={"hybrid": graph_arm, "vector": vector_arm})
        client = TestClient(create_app(root=self.root, engine=engine))
        hybrid = self.ask(client, arm="hybrid", question="Q one")["answer"]
        vector = self.ask(client, arm="vector", question="Q two")["answer"]
        self.assertEqual((hybrid["arm"], hybrid["graph_paths"], vector["arm"], vector["graph_paths"]), ("hybrid", PATHS, "vector", []))
        self.assertEqual((graph_arm.calls, vector_arm.calls), (["Q one"], ["Q two"]))
        self.assertEqual(client.get("/health").json()["engine"]["arms"], ["hybrid", "vector"])

    def test_contract_arms_from_the_environment(self):
        engine = from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_ARMS": "contract"})
        self.assertEqual(sorted(engine.retrievers), ["hybrid", "hybrid_no_walk", "selfgraph_stock", "vector", "vector_filtered"])
        self.assertEqual(engine.retrieve_name, "engine.generation.standin:retrieve")  # the default retriever keeps its own name
        with self.assertRaises(ValueError):
            from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_ARMS": "all"})


class RealParts(Case):
    def test_bound_offline_retriever_keeps_its_stand_in_name(self):
        retrieve = CountingRetrieve(PATHS)
        retrieve.stand_in = True
        retrieve.arm = "standin_hybrid_no_walk"
        retrieve.dataset = FM
        body = self.ask(self.app(retrieve=retrieve))
        self.assertTrue(body["placeholder"])
        self.assertEqual(body["answer"]["arm"], retrieve.arm)

    def test_ask_returns_a_generated_answer_record(self):
        body = self.ask(self.app(), arm="vector", top_k=4, question_id="q1")
        self.assertEqual((body["dataset"], body["placeholder"], "notice" in body), (FM, False, False))
        record = body["answer"]
        self.assertEqual(set(record), ANSWER_FIELDS)
        self.assertEqual((record["arm"], record["question_id"], record["dataset"]), ("vector", "q1", FM))
        self.assertEqual((record["passage_ids"], record["citations"], record["graph_paths"]), (IDS[:4], [IDS[1]], PATHS))
        self.assertEqual(record["answer"], "A made-up answer.")
        self.assertGreater(record["input_tokens"], 0)
        self.assertEqual(self.retrieve.calls, ["What changed at Disney?"])

    def test_token_budget_is_the_context_budget(self):
        self.ask(self.app(), top_k=6, token_budget=180)
        self.assertEqual(self.transport.calls[0].count("[Company:"), 2)   # the first passage whole, the long second cut, no more
        self.ask(self.app(), top_k=6, token_budget=6000, question="And with room?")
        self.assertEqual(self.transport.calls[0].count("[Company:"), 6)

    def test_graph_returns_the_retrieval_result(self):
        client = self.app()
        body = client.get("/graph", params={"dataset": FM, "question": "Disney parks", "top_k": 3}).json()
        self.assertEqual((body["placeholder"], body["retrieval"]), (False, retrieval(IDS[:3], graph_paths=PATHS)))
        self.assertEqual(self.transport.calls, [])       # /graph asks no model

    def test_history_is_still_the_placeholder_and_says_so(self):
        body = self.app().get("/history", params={"dataset": FM, "company": "DIS"}).json()
        self.assertEqual((body["placeholder"], body["notice"]), (True, PLACEHOLDER_NOTICE))
        self.assertEqual([p["fiscal_year"] for p in body["periods"]], [2022, 2023])

    def test_health_describes_the_engine(self):
        self.assertEqual(self.app().get("/health").json()["engine"],
                         {"name": "generation", "placeholder": False, "model": PRICED_MODEL, "retrieve": "retrieve", "mode": "api",
                          "transport": "api", "arms": [], "placeholder_routes": ["history"]})

    def test_a_repeated_question_is_answered_from_disk(self):
        client = self.app()
        first, second = self.ask(client), self.ask(client)
        self.assertEqual((first["answer"], len(self.transport.calls)), (second["answer"], 1))

    def test_requests_are_still_checked(self):
        client = self.app()
        self.assertEqual(self.ask(client, 404, dataset="nasdaq")["error"]["code"], "unknown_dataset")
        self.assertEqual(self.ask(client, 422, arm="standin")["error"]["code"], "invalid_request")
        self.assertEqual(self.ask(client, 503, dataset="finrate")["error"]["code"], "corpus_unavailable")
        self.assertEqual(self.transport.calls, [])


class Failures(Case):
    def test_no_saved_reply_and_no_permission_to_call(self):
        client = self.app(client_for=lambda dataset: replay_client(PRICED_MODEL, self.root / ".cache" / "generation" / dataset))
        self.assertEqual(self.ask(client, 503)["error"]["code"], "model_unavailable")

    def test_spending_cap(self):
        client = self.app(budget=Budget(0.001))
        self.assertEqual(self.ask(client, 503)["error"]["code"], "spending_cap_reached")
        self.assertEqual(self.transport.calls, [])

    def test_spending_is_counted_across_requests(self):
        budget = Budget(1.0)
        client = self.app(transport=Transport(input_tokens=1000, output_tokens=100), budget=budget)
        self.ask(client)
        self.ask(client, question="And at GM?")
        self.ask(client)                                 # a repeat: read from disk, free
        self.assertEqual((round(budget.spent, 6), budget.paid_calls), (0.0003, 2))

    def test_a_passage_outside_the_corpus(self):
        client = self.app(retrieve=lambda question, dataset, top_k, token_budget: retrieval(["XOM_10k_2024.pdf|page_1|chunk_1"]))
        self.assertEqual(self.ask(client, 502)["error"]["code"], "retrieval_error")

    def test_a_model_failure(self):
        client = self.app(transport=Transport(fail_on="Question:"))
        error = self.ask(client, 502)["error"]
        self.assertEqual(error["code"], "model_error")
        self.assertIn("cut off", error["message"])


class Selection(Case):
    def test_the_placeholder_is_the_default(self):
        self.assertIsInstance(from_environment(Store(self.root), {}), PlaceholderEngine)
        self.assertIsInstance(from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "placeholder"}), PlaceholderEngine)
        self.assertEqual(TestClient(create_app(root=self.root)).get("/health").json()["engine"], {"name": "placeholder", "placeholder": True})

    def test_the_default_service_does_not_load_the_model_client(self):
        code = "import sys, backend.app; print('anthropic' in sys.modules, 'engine.generation.generate' in sys.modules)"
        env = {k: v for k, v in os.environ.items() if not k.startswith("CROSSHOLD_")}
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO, env=env)
        self.assertEqual(result.stdout.split(), ["False", "False"], result.stderr)

    def test_generation_with_stand_ins_is_marked_placeholder(self):
        with mock.patch.dict(os.environ, {"CROSSHOLD_ENGINE": "generation"}):
            client = TestClient(create_app())
        self.assertEqual(client.get("/health").json()["engine"],
                         {"name": "generation", "placeholder": True, "model": "stand-in", "retrieve": R.STAND_IN_RETRIEVE,
                          "mode": "stand-in", "transport": "stand-in", "arms": [], "placeholder_routes": ["ask", "graph", "history"]})
        body = self.ask(client, arm="hybrid", top_k=3)
        self.assertEqual((body["placeholder"], body["notice"]), (True, PLACEHOLDER_NOTICE))
        self.assertEqual(body["answer"]["arm"], "standin")              # never the arm that was asked for
        self.assertTrue(body["answer"]["answer"].startswith("[stand-in]"))
        self.assertEqual(len(body["answer"]["passage_ids"]), 3)
        graph = client.get("/graph", params={"dataset": FM, "question": "GM joint ventures", "top_k": 2}).json()
        self.assertEqual((graph["placeholder"], graph["retrieval"]["passage_ids"]), (True, [IDS[3], IDS[4]]))

    def test_a_real_model_without_permission_is_replay_only(self):
        engine = from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_MODEL": PRICED_MODEL})
        self.assertEqual((engine.mode, engine.budget, engine.model), ("replay", None, PRICED_MODEL))
        client = TestClient(create_app(root=self.root, engine=engine))
        self.assertEqual(self.ask(client, 503)["error"]["code"], "model_unavailable")

    def test_permission_needs_a_cap_and_builds_nothing_until_asked(self):
        allow = {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_MODEL": PRICED_MODEL, "CROSSHOLD_ALLOW_API_CALLS": "1"}
        for extra in ({}, {"CROSSHOLD_MAX_USD": "0"}, {"CROSSHOLD_MAX_USD": "lots"}):
            with self.assertRaisesRegex(ValueError, "CROSSHOLD_MAX_USD"):
                from_environment(Store(self.root), {**allow, **extra})
        engine = from_environment(Store(self.root), {**allow, "CROSSHOLD_MAX_USD": "2.50"})
        self.assertEqual((engine.mode, engine.budget.max_usd), ("api", 2.5))   # the SDK client is not built here

    def test_the_claude_code_transport(self):
        allow = {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_MODEL": PRICED_MODEL, "CROSSHOLD_ALLOW_API_CALLS": "1",
                 "CROSSHOLD_MAX_USD": "1", "CROSSHOLD_ANSWER_TRANSPORT": "claude-code"}
        with mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(self.root / "bin")), "CROSSHOLD_CLAUDE_RETRIES": "0"}):
            client = TestClient(create_app(root=self.root, engine=from_environment(Store(self.root), allow)))
            self.assertEqual({k: client.get("/health").json()["engine"][k] for k in ("mode", "transport")}, {"mode": "api", "transport": "claude-code"})
            answered = self.ask(client)["answer"]                # the SDK client cannot be built here (see setUp)
            replay = from_environment(Store(self.root), {**allow, "CROSSHOLD_ALLOW_API_CALLS": "0"})
            replayed = self.ask(TestClient(create_app(root=self.root, engine=replay)))["answer"]
        self.assertEqual((answered["transport"], replay.mode, replay.transport, len(claude_calls(self.root / "bin"))), ("claude-code", "replay", "claude-code", 1))
        self.assertEqual({**replayed, "latency_ms": 0}, {**answered, "latency_ms": 0})
        api_replay = from_environment(Store(self.root), {**allow, "CROSSHOLD_ALLOW_API_CALLS": "0", "CROSSHOLD_ANSWER_TRANSPORT": "api"})
        self.assertEqual(self.ask(TestClient(create_app(root=self.root, engine=api_replay)), 503)["error"]["code"], "model_unavailable")
        with self.assertRaisesRegex(ValueError, "CROSSHOLD_ANSWER_TRANSPORT"):
            from_environment(Store(self.root), {**allow, "CROSSHOLD_ANSWER_TRANSPORT": "codex"})

    def test_bad_configuration(self):
        with self.assertRaisesRegex(ValueError, "use 'placeholder' or 'generation'"):
            from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "magic"})
        with self.assertRaisesRegex(ValueError, "CROSSHOLD_RETRIEVE"):
            from_environment(Store(self.root), {"CROSSHOLD_ENGINE": "generation", "CROSSHOLD_RETRIEVE": "no_such_module:f"})


class RunnerOutput(Case):
    def test_compare_serves_what_the_runner_wrote(self):
        R.run(split="dev", arm="standin", root=self.root, log=lambda line: None)
        written = [json.loads(line) for line in (self.root / "results" / FM / "standin" / "answers.jsonl").read_text().splitlines()]
        client = TestClient(create_app(root=self.root))
        self.assertEqual(client.get("/health").json()["datasets"][FM]["arms_with_answers"], ["standin"])
        for record in written:
            body = client.get("/compare", params={"dataset": FM, "question_id": record["question_id"]}).json()
            self.assertTrue(body["placeholder"])
            self.assertEqual((body["answers"], body["missing_arms"], body["question"]), ([record], [], QUESTIONS[record["question_id"]]))
        for passage_id in written[0]["citations"]:
            self.assertEqual(client.get("/evidence", params={"dataset": FM, "passage_id": passage_id}).json()["passage"], CORPUS[passage_id])

    def test_nothing_reads_or_returns_the_gold(self):
        mark = len(opened)
        client = self.app()
        bodies = [self.ask(client, question=QUESTIONS[DEV[0]], question_id=DEV[0]),
                  client.get("/graph", params={"dataset": FM, "question": QUESTIONS[DEV[0]]}).json(),
                  client.get("/history", params={"dataset": FM, "company": "GM"}).json(), client.get("/health").json()]
        self.assertEqual(forbidden_opens(mark), [])
        self.assertNotIn(SECRET, json.dumps(bodies))


if __name__ == "__main__":
    unittest.main()
