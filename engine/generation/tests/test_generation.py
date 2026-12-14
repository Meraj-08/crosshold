"""Tests for answer generation: context, prompt, answer records, clients and the spending cap.
Run from the repository root: uv run python -m unittest discover -s engine/generation -t .
No test touches the network: constructing the Anthropic SDK client fails the test.
"""
import asyncio, json, shutil, tempfile, unittest
from pathlib import Path
from unittest import mock

from engine.generation import context as C
from engine.generation.generate import (STAND_IN_MODEL, Budget, BudgetExceeded, Generator, NotCached, api_client, cost_usd,
                                        replay_client, stand_in_client)
from engine.generation.tests.support import CORPUS, FM, IDS, PASSAGES, PRICED_MODEL, Transport, fake_client, retrieval

ANSWER_FIELDS = ["question_id", "dataset", "arm", "answer", "explanation", "citations", "passage_ids", "graph_paths",
                 "cost_usd", "latency_ms", "input_tokens", "output_tokens"]


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        patcher = mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("a test tried to build the real API client"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, client, retrieved=None, question="What changed?", arm="hybrid", **options):
        generator = Generator(client, options.pop("corpus", CORPUS), **options)
        return asyncio.run(generator.answer_with_details(question, retrieval() if retrieved is None else retrieved, arm,
                                                         dataset=FM, question_id="q1"))


class Context(Offline):
    def test_header_is_the_contract_line(self):
        self.assertEqual(C.header(PASSAGES[1]), "[Company: DIS | Fiscal year: FY2023 | Form 10-K]")

    def test_header_omits_unknown_fiscal_year(self):
        unknown = dict(PASSAGES[1], fiscal_year=None)
        self.assertEqual(C.header(unknown), "[Company: DIS | Form 10-K]")
        self.assertNotIn("FYNone", C.passage_text(unknown))

    def test_passages_in_ranked_order_then_the_question(self):
        text, shown = C.build_context("  What changed?  ", [PASSAGES[3], PASSAGES[0]], 10_000)
        self.assertEqual(shown, {"P1": IDS[3], "P2": IDS[0]})
        self.assertEqual(text, "<passages>\n"
                               "[P1] [Company: GM | Fiscal year: FY2023 | Form 10-K]\nGeneral Motors joint ventures in China.\n\n"
                               "[P2] [Company: DIS | Fiscal year: FY2022 | Form 10-K]\nDisney segments revenue in 2022 was reported by segment.\n"
                               "</passages>\n\nQuestion: What changed?")

    def test_first_passage_that_does_not_fit_is_cut_and_nothing_follows(self):
        """PASSAGES[1] is long (about 240 estimated tokens). With room for the first passage and part of
        the second, the second is cut and the short third is left out, although it would fit."""
        first = C.estimate_tokens(C.PASSAGE_TEMPLATE.format(rank=1, header=C.header(PASSAGES[0]), text=PASSAGES[0]["text"]))
        budget = first + 150
        text, shown = C.build_context("Q?", PASSAGES[:3], budget)
        self.assertEqual(list(shown), ["P1", "P2"])
        self.assertIn(C.CUT_MARKER, text)
        self.assertNotIn(PASSAGES[2]["text"], text)
        blocks = text[len("<passages>\n"):text.index("\n</passages>")]
        self.assertLessEqual(C.estimate_tokens(blocks), budget)
        self.assertGreater(C.estimate_tokens(blocks), budget - 20)   # the cut uses the room that was left

    def test_a_cut_too_short_to_be_useful_is_left_out(self):
        first = C.estimate_tokens(C.PASSAGE_TEMPLATE.format(rank=1, header=C.header(PASSAGES[0]), text=PASSAGES[0]["text"]))
        text, shown = C.build_context("Q?", PASSAGES[:3], first + C.MIN_TRUNCATED_TOKENS - 5)
        self.assertEqual(list(shown), ["P1"])
        self.assertNotIn(C.CUT_MARKER, text)

    def test_an_oversized_first_passage_is_cut_not_dropped(self):
        text, shown = C.build_context("Q?", [PASSAGES[1], PASSAGES[0]], 150)
        self.assertEqual(shown, {"P1": IDS[1]})
        self.assertIn(C.CUT_MARKER, text)

    def test_the_rule_is_deterministic(self):
        self.assertEqual(C.build_context("Q?", PASSAGES, 300), C.build_context("Q?", PASSAGES, 300))

    def test_a_repeated_passage_is_shown_once(self):
        _, shown = C.build_context("Q?", [PASSAGES[0], PASSAGES[3], PASSAGES[0]], 10_000)
        self.assertEqual(shown, {"P1": IDS[0], "P2": IDS[3]})

    def test_no_passages(self):
        text, shown = C.build_context("Q?", [], 10_000)
        self.assertEqual((shown, C.NO_PASSAGES in text, text.endswith("Question: Q?")), ({}, True, True))

    def test_another_token_counter_can_be_plugged_in(self):
        _, shown = C.build_context("Q?", PASSAGES, 3, count=lambda text: 1)   # every passage costs one token
        self.assertEqual(len(shown), 3)

    def test_text_comes_from_the_corpus_not_from_the_arm(self):
        altered = retrieval(IDS[:2])
        altered["passages"] = ["text an arm rewrote", "more rewritten text"]
        self.assertEqual(C.resolve_passages(altered, CORPUS), PASSAGES[:2])
        with self.assertRaisesRegex(KeyError, "not in the corpus"):
            C.resolve_passages(retrieval(["XOM_10k_2024.pdf|page_1|chunk_1"]), CORPUS)

    def test_without_a_corpus_the_retrieval_must_carry_passage_objects(self):
        self.assertEqual(C.resolve_passages({"passage_ids": IDS[:2], "passages": PASSAGES[:2]}), PASSAGES[:2])
        with self.assertRaisesRegex(ValueError, "passage object"):
            C.resolve_passages(retrieval(IDS[:2]))

    def test_checksum_covers_the_prompt_and_the_rule(self):
        before = C.prompt_checksum()
        self.assertEqual(before, C.prompt_checksum())
        for name, value in [("SYSTEM_PROMPT", C.SYSTEM_PROMPT + " Be brief."), ("HEADER_TEMPLATE", "[{company} {fiscal_year} {filing_type}]"),
                            ("CHARS_PER_TOKEN", 3), ("MIN_TRUNCATED_TOKENS", 50)]:
            with mock.patch.object(C, name, value):
                self.assertNotEqual(C.prompt_checksum(), before, name)


class AnswerRecord(Offline):
    def test_record_has_the_contract_fields(self):
        transport = Transport(citations=["P2", "P1"], input_tokens=1000, output_tokens=100)
        record, details = self.ask(fake_client(self.tmp, transport), retrieval(IDS[:4]))
        self.assertEqual(list(record), ANSWER_FIELDS)
        self.assertEqual((record["question_id"], record["dataset"], record["arm"]), ("q1", FM, "hybrid"))
        self.assertEqual((record["answer"], record["explanation"]), ("A made-up answer.", "A made-up explanation."))
        self.assertEqual(record["citations"], [IDS[1], IDS[0]])
        self.assertEqual(record["passage_ids"], IDS[:4])
        self.assertEqual((record["input_tokens"], record["output_tokens"]), (1000, 100))
        self.assertEqual(record["cost_usd"], 0.00015)               # 1,000 in at $0.10 and 100 out at $0.50 per million
        self.assertGreaterEqual(record["latency_ms"], 7)            # retrieval time plus model time
        self.assertIsInstance(record["latency_ms"], int)
        self.assertEqual(details, {"from_disk": False, "dropped_citations": [], "passages_shown": 4})

    def test_the_model_reads_the_question_and_the_passages_only(self):
        transport = Transport()
        self.ask(fake_client(self.tmp, transport), retrieval(IDS[:2]), question="What changed?")
        self.assertEqual(transport.calls, [C.build_context("What changed?", PASSAGES[:2], 6000)[0]])

    def test_graph_paths_are_carried_but_not_shown_to_the_model(self):
        paths = [[{"from": "DIS", "relation": "DISTINCTIVE_RELATION", "to": "Parks", "passage_id": IDS[2]}]]
        transport = Transport()
        record, _ = self.ask(fake_client(self.tmp, transport), retrieval(IDS[:3], graph_paths=paths))
        self.assertEqual(record["graph_paths"], paths)
        self.assertNotIn("DISTINCTIVE_RELATION", transport.calls[0])
        plain = Transport()
        self.ask(fake_client(self.tmp / "other", plain), retrieval(IDS[:3]))
        self.assertEqual(transport.calls, plain.calls)    # an arm with paths and one without are asked identically

    def test_every_arm_is_asked_the_same_way(self):
        transport = Transport()
        client = fake_client(self.tmp, transport)
        first, _ = self.ask(client, retrieval(IDS[:3]), arm="vector")
        second, details = self.ask(fake_client(self.tmp, transport), retrieval(IDS[:3]), arm="hybrid")
        self.assertEqual((len(transport.calls), details["from_disk"]), (1, True))   # same request, so one model call
        self.assertEqual({**first, "arm": "hybrid"}, second)

    def test_citations_are_only_passages_the_model_was_shown(self):
        first = C.estimate_tokens(C.PASSAGE_TEMPLATE.format(rank=1, header=C.header(PASSAGES[0]), text=PASSAGES[0]["text"]))
        transport = Transport(citations=["[p1]", " P2 ", "P1", "P9", IDS[0], IDS[3], "DIS filing", "P3"])
        record, details = self.ask(fake_client(self.tmp, transport), retrieval(IDS[:4]), context_budget=first + 150)
        self.assertEqual(record["citations"], [IDS[0], IDS[1]])     # P1 and P2 were shown; P3 and P4 were cut by the budget
        self.assertEqual(details["dropped_citations"], ["P9", IDS[3], "DIS filing", "P3"])
        self.assertEqual(record["passage_ids"], IDS[:4])            # the ranked list is kept whole for retrieval scoring
        self.assertEqual(details["passages_shown"], 2)

    def test_empty_retrieval_still_gets_a_record(self):
        record, details = self.ask(fake_client(self.tmp, Transport(citations=["P1"])), retrieval([]))
        self.assertEqual((record["passage_ids"], record["citations"], details["dropped_citations"]), ([], [], ["P1"]))

    def test_cost_uses_the_list_prices_of_llm_py(self):
        self.assertEqual(cost_usd("claude-opus-5-5", 8000, 800), 0.048)
        self.assertEqual(cost_usd("claude-sonnet-5-5", 8000, 800), 0.024)
        self.assertEqual(cost_usd(STAND_IN_MODEL, 8000, 800), 0.0)


class Clients(Offline):
    def test_stand_in_says_what_it_is_and_costs_nothing(self):
        record, _ = self.ask(stand_in_client(self.tmp), retrieval(IDS[:3]), arm="standin")
        self.assertTrue(record["answer"].startswith("[stand-in]") and record["explanation"].startswith("[stand-in]"))
        self.assertEqual((record["citations"], record["cost_usd"]), (IDS[:2], 0.0))
        self.assertTrue(Generator(stand_in_client(self.tmp)).stand_in)
        self.assertFalse(Generator(fake_client(self.tmp)).stand_in)

    def test_a_saved_reply_is_reused_with_its_original_tokens_cost_and_time(self):
        transport = Transport(input_tokens=1000, output_tokens=100)
        first, _ = self.ask(fake_client(self.tmp, transport))
        again, details = self.ask(fake_client(self.tmp, transport))
        self.assertEqual((first, details["from_disk"], len(transport.calls)), (again, True, 1))

    def test_replay_serves_saved_replies_and_never_calls(self):
        with self.assertRaises(NotCached):
            self.ask(replay_client(PRICED_MODEL, self.tmp))
        first, _ = self.ask(fake_client(self.tmp, Transport()))
        replayed, details = self.ask(replay_client(PRICED_MODEL, self.tmp))
        self.assertEqual((replayed, details["from_disk"]), (first, True))
        with self.assertRaises(NotCached):                      # a different question has no saved reply
            self.ask(replay_client(PRICED_MODEL, self.tmp), question="Something else?")
        with self.assertRaises(NotCached):                      # nor does another model
            self.ask(replay_client("claude-opus-5-5", self.tmp))

    def test_fresh_asks_again(self):
        transport = Transport()
        self.ask(fake_client(self.tmp, transport))
        _, details = self.ask(fake_client(self.tmp, transport, fresh=True))
        self.assertEqual((len(transport.calls), details["from_disk"]), (2, False))

    def test_usage_is_logged_by_llm_py(self):
        self.ask(fake_client(self.tmp, Transport(input_tokens=1000, output_tokens=100)))
        self.ask(fake_client(self.tmp, Transport()))
        rows = [json.loads(line) for line in (self.tmp / "usage.jsonl").read_text().splitlines()]
        self.assertEqual([(r["task"], r["model"], r["cached"], r["cost_usd"]) for r in rows],
                         [("Answer", PRICED_MODEL, False, 0.00015), ("Answer", PRICED_MODEL, True, 0.00015)])

    def test_the_real_client_needs_a_priced_model(self):
        with self.assertRaisesRegex(ValueError, "no list price"):
            api_client("some-unpriced-model", self.tmp)
        with self.assertRaisesRegex(AssertionError, "real API client"):   # and this suite cannot build it
            api_client(PRICED_MODEL, self.tmp)

    def test_the_real_client_refuses_the_claude_code_transport(self):
        with mock.patch.dict("os.environ", {"CROSSHOLD_LLM_TRANSPORT": "claude-code"}):
            with self.assertRaisesRegex(ValueError, "extraction only"):
                api_client(PRICED_MODEL, self.tmp)


class SpendingCap(Offline):
    def test_a_call_that_could_pass_the_cap_is_not_made(self):
        transport = Transport()
        with self.assertRaises(BudgetExceeded):
            self.ask(fake_client(self.tmp, transport), budget=Budget(0.001))   # worst case of one call is about $0.0043
        self.assertEqual(transport.calls, [])

    def test_a_call_settles_to_what_it_cost(self):
        budget, transport = Budget(1.0), Transport(input_tokens=1000, output_tokens=100)
        self.ask(fake_client(self.tmp, transport), budget=budget)
        self.assertEqual((round(budget.spent, 6), budget.reserved, budget.paid_calls), (0.00015, 0.0, 1))

    def test_saved_replies_are_free(self):
        budget = Budget(1.0)
        self.ask(fake_client(self.tmp, Transport()))
        self.ask(fake_client(self.tmp, Transport()), budget=budget)
        self.assertEqual((budget.spent, budget.paid_calls), (0.0, 0))

    def test_a_failed_call_counts_its_worst_case(self):
        budget = Budget(1.0)
        with self.assertRaisesRegex(RuntimeError, "cut off"):
            self.ask(fake_client(self.tmp, Transport(fail_on="What changed?")), budget=budget)
        self.assertGreater(budget.spent, 0.004)
        self.assertEqual((budget.reserved, budget.paid_calls), (0.0, 1))

    def test_reservations_in_flight_count_against_the_cap(self):
        budget = Budget(0.010)
        budget.reserve(0.004)
        budget.reserve(0.004)
        with self.assertRaises(BudgetExceeded):
            budget.reserve(0.004)
        budget.settle(0.004, 0.001)
        budget.reserve(0.004)   # room again once a call has settled below its worst case
        self.assertEqual((round(budget.spent, 6), round(budget.reserved, 6)), (0.001, 0.008))


if __name__ == "__main__":
    unittest.main()
