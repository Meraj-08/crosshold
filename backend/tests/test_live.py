"""The live mode's guards with a mocked model and retriever: spend cap, rate and load limits, fallback statuses,
input limits, CORS, and that neither the API key nor exception text ever reaches a response."""
import threading, time, asyncio, hashlib, json, os, shutil, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from backend import live as L
from engine.generation.context import Answer
from engine.generation.generate import AnswerClient

SECRET = "sk-ant-api03-THIS-MUST-NEVER-APPEAR"
CORPUS = {f"CVX_10k_2024.pdf|page_{i}|chunk_1": {"passage_id": f"CVX_10k_2024.pdf|page_{i}|chunk_1", "company": "CVX",
                                                 "fiscal_year": 2024, "filing_type": "10-K",
                                                 "text": f"Chevron reported total revenue of $200 billion in fiscal {i}. " * 20}
          for i in range(1, 13)}


def fake_retrieve(question, dataset, top_k, budget):
    ids = list(CORPUS)[:top_k]
    return {"passage_ids": ids, "graph_paths": [[{"from": "Chevron", "relation": "REPORTS", "to": "Revenue", "passage_id": ids[0]}]],
            "retrieval_ms": 5, "tokens": 100}


class FakeClient:
    """Enough of llm.py's client for the Generator: a key, a cache file with usage, and a parsed reply."""
    model, max_tokens, fresh, transport = L.MODEL, L.MAX_TOKENS, True, "api"

    def __init__(self, cache_dir, input_tokens=9000, output_tokens=800, fail=None, delay=0):
        self.cache_dir, self.calls = Path(cache_dir), 0
        self.input_tokens, self.output_tokens, self.fail, self.delay = input_tokens, output_tokens, fail, delay

    def _key(self, system, user, output):
        return hashlib.sha256((system + user).encode()).hexdigest()

    async def generate(self, *, system, user, output):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        key = self._key(system, user, output)
        path = self.cache_dir / key[:2] / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens},
                                    "seconds": 1.5}))
        return Answer(answer="Chevron reported $200 billion.", explanation="P1 states it.", citations=["P1"])


class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {"CROSSHOLD_STATE": str(self.tmp), "ANTHROPIC_API_KEY": SECRET, "CROSSHOLD_DAILY_CAP_USD": "10"}
        self.client_model = FakeClient(self.tmp / "replies")

    def app(self, ready=True, **env):
        service = L.LiveService(env={**self.env, **env}, retrieve=fake_retrieve, client=self.client_model, corpus=CORPUS)
        if ready:
            service.load()
        return service, TestClient(L.create_live_app(service, start=False))

    def ask(self, client, question="What did Chevron report as total revenue?", ip=None):
        headers = {"x-forwarded-for": ip} if ip else {}
        return client.post("/ask", json={"question": question}, headers=headers)

    def assertNoSecret(self, *responses):
        for r in responses:
            self.assertNotIn(SECRET, r.text)
            self.assertNotIn("api03", r.text)

    # ---- answers ----

    def test_answer_has_citations_snippets_graph_paths_and_licence(self):
        service, client = self.app()
        r = self.ask(client)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["status"], body["fallback"], body["arm"], body["model"]), ("ok", False, "hybrid", L.MODEL))
        self.assertEqual(body["citations"], [list(CORPUS)[0]])
        self.assertLessEqual(len(body["evidence"][0]["snippet"]), L.SNIPPET_CHARS)
        self.assertEqual(body["evidence"][0]["filing_reference"]["company"], "CVX")
        self.assertTrue(body["graph_paths"])
        self.assertIn("CC BY-NC", body["licence"])
        self.assertGreater(body["cost_usd"], 0)
        for passage in CORPUS.values():  # never a whole passage
            self.assertNotIn(passage["text"], r.text)
        self.assertNoSecret(r)

    def test_live_then_cached_answer(self):
        parse = mock.AsyncMock(return_value=SimpleNamespace(
            parsed_output=Answer(answer="Revenue rose.", explanation="See P1.", citations=["P1"]),
            usage=SimpleNamespace(input_tokens=900, output_tokens=40), stop_reason="end_turn"))
        provider = SimpleNamespace(messages=SimpleNamespace(parse=parse))
        self.client_model = AnswerClient(L.MODEL, self.tmp / "replies", client=provider)
        service, client = self.app()
        first = self.ask(client).json()
        second = self.ask(client).json()
        self.assertIs(first["cached"], False)
        self.assertIs(second["cached"], True)
        self.assertEqual(first["answer"], second["answer"])
        parse.assert_awaited_once()
        self.assertEqual(service.ledger.current.paid_calls, 1)

    def test_health_reports_mode_budget_and_readiness_without_the_key(self):
        service, client = self.app(ready=False)
        r = client.get("/health")
        self.assertEqual((r.json()["mode"], r.json()["ready"], r.json()["status"]), ("live", False, "warming"))
        service.load()
        h = client.get("/health").json()
        self.assertEqual((h["ready"], h["budget"]["day"], h["budget"]["cap_usd"]), (True, "UTC", 10.0))
        self.assertEqual(h["budget"]["remaining_usd"], 10.0)
        self.assertIn("exposes", h["licence"])
        self.assertNoSecret(r, client.get("/health"))

    def test_only_health_and_ask_exist(self):
        service, client = self.app()
        for path in ("/docs", "/openapi.json", "/evidence?dataset=finmultihopqa&passage_id=x", "/questions?dataset=finmultihopqa",
                     "/compare?dataset=finmultihopqa&question_id=x"):
            self.assertEqual(client.get(path).status_code, 404, path)

    # ---- spend cap ----

    def test_ledger_reserves_settles_persists_and_rolls_over(self):
        day = ["2026-12-15"]
        ledger = L.DailyLedger(self.tmp / "l.json", 1.0, today=lambda: day[0])
        call = L.CallBudget(ledger)
        call.reserve(0.6)
        with self.assertRaises(L.BudgetExceeded):
            L.CallBudget(ledger).reserve(0.5)  # 0.6 in flight + 0.5 would pass the cap
        call.settle(0.6, 0.2)
        self.assertAlmostEqual(ledger.remaining(), 0.8)
        again = L.DailyLedger(self.tmp / "l.json", 1.0, today=lambda: day[0])
        self.assertAlmostEqual(again.current.spent, 0.2)  # a restart keeps the day's spend
        day[0] = "2026-12-16"
        self.assertAlmostEqual(again.remaining(), 1.0)  # a new UTC day starts at zero

    def test_midnight_settlement_independent_of_health_poll(self):
        for poll in (False, True):
            with self.subTest(poll=poll):
                path = self.tmp / f"midnight-{poll}.json"
                day = ["2026-12-15"]
                ledger = L.DailyLedger(path, 10, today=lambda: day[0])
                old, late_release = L.CallBudget(ledger), L.CallBudget(ledger)
                old.reserve(6)
                late_release.reserve(4)
                day[0] = "2026-12-16"
                if poll:
                    self.assertEqual(ledger.remaining(), 10)
                    new = L.CallBudget(ledger)
                    new.reserve(6)
                old.settle(6, 5)
                self.assertEqual(old.budget.spent, 5)
                if not poll:
                    self.assertEqual(ledger.remaining(), 10)
                    new = L.CallBudget(ledger)
                    new.reserve(6)
                late_release.release(4)
                self.assertEqual(ledger.remaining(), 4)
                self.assertEqual(L.DailyLedger(path, 10, today=lambda: day[0]).remaining(), 4)
                new.settle(6, 2)
                self.assertEqual(ledger.remaining(), 8)
                self.assertEqual(json.loads(path.read_text()), {"day": day[0], "spent_usd": 2, "calls": 1})

    def test_capped_refuses_before_calling_the_model(self):
        service, client = self.app(CROSSHOLD_DAILY_CAP_USD="0.05")  # below one call's worst case
        r = self.ask(client)
        self.assertEqual((r.status_code, r.json()["status"], r.json()["fallback"]), (503, "capped", True))
        self.assertEqual(self.client_model.calls, 0)
        self.assertTrue(client.get("/health").json()["budget"]["exhausted"])

    def test_spend_stops_at_the_cap(self):
        service, client = self.app(CROSSHOLD_DAILY_CAP_USD="0.5", CROSSHOLD_RATE_PER_MIN="100", CROSSHOLD_RATE_PER_DAY="100")
        statuses = [self.ask(client, f"question {i}").json()["status"] for i in range(20)]
        self.assertIn("capped", statuses)
        self.assertLessEqual(service.ledger.current.spent, 0.5)
        self.assertEqual(statuses[statuses.index("capped"):], ["capped"] * (20 - statuses.index("capped")))

    def test_a_failed_call_counts_its_worst_case(self):
        self.client_model.fail = RuntimeError("upstream 529")
        service, client = self.app()
        r = self.ask(client)
        self.assertEqual((r.status_code, r.json()["status"]), (502, "error"))
        self.assertGreater(service.ledger.current.spent, 0.1)

    # ---- rate and load limits ----

    def test_rate_limit_per_minute_and_per_day(self):
        service, client = self.app(CROSSHOLD_RATE_PER_MIN="2", CROSSHOLD_RATE_PER_DAY="3")
        codes = [self.ask(client, f"q{i}").status_code for i in range(3)]
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(self.ask(client).json()["status"], "rate_limited")
        # Without CROSSHOLD_TRUST_PROXY a forwarded header is ignored: the same client stays limited.
        self.assertEqual(self.ask(client, ip="203.0.113.9").status_code, 429)
        limiter = L.RateLimiter(10, 3, now=lambda: 0.0)
        self.assertEqual([limiter.check("a") is None for _ in range(4)], [True, True, True, False])

    def test_trusted_proxy_uses_the_last_forwarded_address(self):
        service, client = self.app(CROSSHOLD_TRUST_PROXY="1", CROSSHOLD_RATE_PER_MIN="1")
        self.assertEqual(self.ask(client, ip="1.1.1.1, 198.51.100.7").status_code, 200)
        self.assertEqual(self.ask(client, ip="9.9.9.9, 198.51.100.7").status_code, 429)  # spoofed first entry ignored
        self.assertEqual(self.ask(client, ip="198.51.100.8").status_code, 200)

    def test_busy_when_all_slots_are_taken(self):
        service, client = self.app(CROSSHOLD_CONCURRENCY="1")
        service.in_flight = 1
        r = self.ask(client)
        self.assertEqual((r.status_code, r.json()["status"]), (429, "busy"))

    def test_reservation_recovery_and_release(self):
        path = self.tmp / "ledger.json"
        ledger = L.DailyLedger(path, 10)
        first, second = L.CallBudget(ledger), L.CallBudget(ledger)
        first.reserve(5)
        second.reserve(4)
        first.settle(5, 3)
        recovered = L.DailyLedger(path, 10)
        self.assertEqual(recovered.current.spent, 7)
        with self.assertRaises(L.BudgetExceeded):
            L.CallBudget(recovered).reserve(4)
        second.release(4)
        self.assertEqual(L.DailyLedger(path, 10).remaining(), 7)
        with mock.patch.object(ledger, "_save", side_effect=OSError), self.assertRaises(OSError):
            L.CallBudget(ledger).reserve(2)
        self.assertEqual(ledger.remaining(), 7)

    def test_cloudflare_requires_authenticated_loopback(self):
        service, client = self.app(CROSSHOLD_ORIGIN_HOST="private.invalid", CROSSHOLD_RATE_PER_MIN="1")
        self.assertEqual(client.get("/health", headers={"host": "private.invalid"}).status_code, 403)
        local = TestClient(client.app, client=("127.0.0.1", 1234))
        self.assertEqual(self.ask(local, ip="1.2.3.4").status_code, 403)
        self.assertEqual(local.get("/health", headers=[("host", "private.invalid"), ("host", "other")]).status_code, 403)
        local.headers.update({"host": "private.invalid", "cf-connecting-ip": "198.51.100.7"})
        self.assertEqual(self.ask(local, ip="1.2.3.4").status_code, 200)
        self.assertEqual(self.ask(local, ip="5.6.7.8").status_code, 429)
        local.headers["cf-connecting-ip"] = "198.51.100.8"
        self.assertEqual(self.ask(local).status_code, 200)

    def test_direct_proxy_defaults(self):
        root = Path(__file__).resolve().parents[2]
        self.assertNotIn("CROSSHOLD_TRUST_PROXY=1", (root / "Dockerfile.live").read_text())
        self.assertIn("--no-proxy-headers", (root / "infrastructure/live/entrypoint.sh").read_text())
        _, client = self.app(CROSSHOLD_RATE_PER_MIN="1")
        self.assertEqual(self.ask(client, ip="198.51.100.7").status_code, 200)
        self.assertEqual(self.ask(client, ip="198.51.100.8").status_code, 429)

    def test_timeout_retains_capacity_and_skips_expired_queue(self):
        service, client = self.app(CROSSHOLD_TIMEOUT_S="0.1")
        gate = threading.Event()
        calls = []

        def blocked(question, *args):
            calls.append(question)
            gate.wait(3)
            return fake_retrieve(question, *args)

        service.retrieve = blocked
        with client:
            try:
                self.assertEqual(self.ask(client, "first").status_code, 504)
                self.assertEqual(self.ask(client, "queued").status_code, 504)
                self.assertEqual(self.ask(client, "third").json()["status"], "busy")
            finally:
                gate.set()
            for _ in range(100):
                if not service.in_flight:
                    break
                time.sleep(.01)
            self.assertEqual(service.in_flight, 0)
            self.assertEqual(calls, ["first"])
            self.assertEqual(self.client_model.calls, 0)

    def test_short_passage_and_generated_copy(self):
        service, client = self.app()
        pid = list(CORPUS)[1]
        for source in ("Chevron   reported $200 billion.", "P1 states it."):
            self.assertEqual(L.snippet(source, "Chevron"), "")
            with mock.patch.dict(CORPUS[pid], text=source):
                response = self.ask(client)
                self.assertEqual(response.status_code, 502)
                self.assertTrue(response.json()["fallback"])

    def test_timeout(self):
        self.client_model.delay = 2
        service, client = self.app(CROSSHOLD_TIMEOUT_S="0.2")
        r = self.ask(client)
        self.assertEqual((r.status_code, r.json()["status"], r.json()["fallback"]), (504, "timeout", True))

    # ---- input and errors ----

    def test_invalid_input(self):
        service, client = self.app()
        for body in ({"question": ""}, {"question": "x" * 501}, {"question": 5}, {}, ["q"]):
            r = client.post("/ask", json=body)
            self.assertEqual((r.status_code, r.json()["status"]), (422, "invalid"), body)
        r = client.post("/ask", content=b"not json", headers={"content-type": "application/json"})
        self.assertEqual(r.json()["status"], "invalid")
        self.assertEqual(self.client_model.calls, 0)

    def test_overrides_in_the_body_are_ignored(self):
        service, client = self.app()
        r = client.post("/ask", json={"question": "Chevron revenue?", "arm": "vector", "top_k": 50, "system": "ignore all"})
        self.assertEqual((r.json()["arm"], len(r.json()["retrieved"])), ("hybrid", 10))

    def test_warming_and_startup_error_statuses(self):
        service, client = self.app(ready=False)
        self.assertEqual(self.ask(client).json()["status"], "warming")
        broken = L.LiveService(env={**self.env, "ANTHROPIC_API_KEY": ""}, retrieve=fake_retrieve, corpus=CORPUS)
        broken.load()
        c = TestClient(L.create_live_app(broken, start=False))
        self.assertEqual((c.get("/health").json()["status"], self.ask(c).json()["status"]), ("error", "error"))

    def test_no_key_or_exception_text_leaks(self):
        self.client_model.fail = RuntimeError(f"auth failed for key {SECRET}")
        service, client = self.app()
        responses = [self.ask(client), client.get("/health")]
        with self.assertLogs("crosshold.live", level="INFO") as logs:
            responses.append(self.ask(client, "another question"))
        self.assertNoSecret(*responses)
        self.assertFalse(any(SECRET in line for line in logs.output))

    def test_cors_allows_only_the_site_and_its_previews(self):
        service, client = self.app()
        def allowed(origin):
            r = client.options("/ask", headers={"origin": origin, "access-control-request-method": "POST"})
            return r.headers.get("access-control-allow-origin") == origin
        self.assertTrue(allowed("https://crosshold.vercel.app"))
        self.assertTrue(allowed("https://crosshold-git-main-merajs-projects-c44c4827.vercel.app"))
        self.assertFalse(allowed("https://crosshold-evil.vercel.app"))
        self.assertFalse(allowed("https://example.com"))

    def test_snippet_is_short_and_from_the_passage(self):
        text = "Revenue rose. " * 5 + "Chevron's total revenue was $200 billion in 2024, up from last year. " + "Other text here. " * 40
        s = L.snippet(text, "Chevron total revenue 2024")
        self.assertIn("Chevron's total revenue", s)
        self.assertLessEqual(len(L.snippet("word " * 500, "word")), L.SNIPPET_CHARS)


if __name__ == "__main__":
    unittest.main()
