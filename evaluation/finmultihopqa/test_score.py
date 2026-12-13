"""Tests for score.py on small synthetic runs. Run: uv run python -m unittest discover -s evaluation/finmultihopqa

fixtures/frozen holds six made-up questions (five reported, one tuning, two in the test subset).
fixtures/results holds two made-up arms whose expected scores are worked out by hand below:

question                                 gold  alpha                                   beta
A qualitative_2hop_cross_company-00001   2     both gold, ranks 1 and 3                the same ranking as alpha
B quantitative_3hop_cross_year_type1-..  3     1 gold at rank 2, other years absent    all 3 gold
C qualitative_2hop_intra_doc-00003       1     empty retrieval                         right company, wrong year
D quantitative_2hop_cross_company-00004  2     another company only                    1 gold, other company in wrong year
E quantitative_3hop_intra_doc_type2-..   3     right filing, first gold at rank 11     no record
"""
import contextlib, io, json, shutil, sys, tempfile, unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score as S

FROZEN, RESULTS = HERE / "fixtures" / "frozen", HERE / "fixtures" / "results"
A, B, C, D, E, F = ("qualitative_2hop_cross_company-00001", "quantitative_3hop_cross_year_type1-00002",
                    "qualitative_2hop_intra_doc-00003", "quantitative_2hop_cross_company-00004",
                    "quantitative_3hop_intra_doc_type2-00005", "qualitative_2hop_cross_year-00006")


def run(split="retrieval", arms=("alpha", "beta"), results=RESULTS, **kw):
    return S.score(split, list(arms), results_dir=results, frozen_dir=FROZEN, **kw)

def record(arm, question, **changes):
    r = {"question_id": question, "dataset": "finmultihopqa", "arm": arm, "answer": "", "explanation": "",
         "citations": [], "passage_ids": [], "graph_paths": [], "cost_usd": 0.0, "latency_ms": 1,
         "input_tokens": 1, "output_tokens": 1}
    r.update(changes)
    return {k: v for k, v in r.items() if v is not ...}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, arm, records):
        """Write an arm into a scratch results directory. A str record is written as a raw line."""
        (self.tmp / arm).mkdir(exist_ok=True)
        (self.tmp / arm / "answers.jsonl").write_text(
            "".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records))
        return self.tmp

    def assertMean(self, summary, metric, expected):
        self.assertAlmostEqual(summary["metrics"][metric]["mean"], expected, places=5, msg=metric)


class RetrievalScores(Fixture):
    def test_alpha_overall(self):
        result, _ = run()
        self.assertEqual((result["split"], result["questions"], result["k"]), ("retrieval", 5, 10))
        o = result["arms"]["alpha"]["overall"]
        for metric, expected in {"recall": (1 + 1 / 3) / 5, "mrr": 1.5 / 5, "chain": 0.2,
                                 "outcome_incomplete_chain": 0.2, "outcome_wrong_company": 0.2,
                                 "outcome_wrong_fiscal_year": 0.0, "outcome_missing_evidence": 0.4,
                                 "miss_wrong_company": 0.2, "miss_wrong_fiscal_year": (2 / 3) / 5,
                                 "miss_missing_evidence": 0.4}.items():
            self.assertMean(o, metric, expected)

    def test_per_question_outcomes(self):
        _, rows = run()
        self.assertEqual([rows["alpha"][q]["outcome"] for q in (A, B, C, D, E)],
                         ["complete", "incomplete_chain", "missing_evidence", "wrong_company", "missing_evidence"])
        self.assertEqual([rows["beta"][q]["outcome"] for q in (A, B, C, D, E)],
                         ["complete", "complete", "wrong_fiscal_year", "incomplete_chain", "missing_evidence"])

    def test_recall_and_missed_causes_add_up_to_one(self):
        _, rows = run()
        for arm in rows:
            for q, row in rows[arm].items():
                v = row["values"]
                self.assertAlmostEqual(v["recall"] + sum(v[f"miss_{c}"] for c in S.CAUSES), 1.0, msg=(arm, q))
                self.assertAlmostEqual(v["chain"] + sum(v[f"outcome_{o}"] for o in S.OUTCOMES[1:]), 1.0, msg=(arm, q))

    def test_rank_cutoff(self):
        """Alpha's only gold passage for E sits at rank 11: outside k=10, inside k=11."""
        _, at10 = run()
        _, at11 = run(k=11)
        self.assertEqual((at10["alpha"][E]["values"]["recall"], at10["alpha"][E]["values"]["mrr"]), (0.0, 0.0))
        self.assertAlmostEqual(at11["alpha"][E]["values"]["recall"], 1 / 3)
        self.assertAlmostEqual(at11["alpha"][E]["values"]["mrr"], 1 / 11)
        self.assertEqual(at11["alpha"][E]["outcome"], "incomplete_chain")

    def test_empty_retrieval(self):
        _, rows = run()
        v = rows["alpha"][C]["values"]
        self.assertEqual((v["recall"], v["mrr"], v["chain"], v["miss_missing_evidence"]), (0.0, 0.0, 0.0, 1.0))
        self.assertEqual((v["citation_recall"], v["citation_precision"], v["citation_unretrieved"]), (0.0, 0.0, 0.0))

    def test_repeated_passage_ids_use_up_ranks(self):
        gold = json.loads((FROZEN / "gold_passages.json").read_text())[C]
        row = S.score_question(C, gold, record("x", C, passage_ids=["GM_10k_2024.pdf|page_1|chunk_1"] * 10 + gold))
        self.assertEqual(row["values"]["recall"], 0.0)


class CitationScores(Fixture):
    def test_citations_are_scored_apart_from_passage_ids(self):
        result, rows = run()
        o = result["arms"]["alpha"]["overall"]
        self.assertMean(o, "citation_recall", (1 + 1 / 3 + 0 + 0 + 1 / 3) / 5)
        self.assertMean(o, "citation_precision", (1 + 0.5 + 0 + 0 + 1) / 5)
        self.assertMean(o, "citation_chain", 0.2)
        self.assertMean(o, "citation_unretrieved", 0.2)
        # E: the cited gold passage is at rank 11, so it counts as a citation but not as retrieved at 10.
        self.assertEqual(rows["alpha"][E]["values"]["recall"], 0.0)
        self.assertAlmostEqual(rows["alpha"][E]["values"]["citation_recall"], 1 / 3)
        # B cites a passage that was never retrieved.
        self.assertEqual(rows["alpha"][B]["values"]["citation_unretrieved"], 1.0)

    def test_retrieval_only_leaves_citations_out(self):
        result, rows = run(retrieval_only=True)
        self.assertTrue(result["retrieval_only"])
        self.assertFalse([m for m in result["arms"]["alpha"]["overall"]["metrics"] if m.startswith("citation")])
        self.assertNotIn("citation_recall", rows["alpha"][A]["values"])
        results = self.write("alpha", [record("alpha", A, citations=...)])
        run(arms=["alpha"], results=results, retrieval_only=True)
        with self.assertRaisesRegex(S.ScoreError, "citations must be a list"):
            run(arms=["alpha"], results=results)


class CostAndLatency(Fixture):
    def test_cost_summary(self):
        result, _ = run()
        c = result["arms"]["alpha"]["overall"]["cost"]
        self.assertEqual(c["n"], 5)
        self.assertAlmostEqual(c["cost_usd"]["mean"], 0.03)
        self.assertAlmostEqual(c["cost_usd"]["total"], 0.15)
        self.assertEqual((c["input_tokens"]["total"], c["output_tokens"]["total"]), (15000, 1500))
        self.assertEqual((c["latency_ms"]["median"], c["latency_ms"]["p95"]), (300, 480))

    def test_cost_covers_answered_questions_only(self):
        c = run()[0]["arms"]["beta"]["overall"]["cost"]
        self.assertEqual(c["n"], 4)
        self.assertAlmostEqual(c["cost_usd"]["mean"], 0.02)
        self.assertEqual((c["latency_ms"]["median"], c["latency_ms"]["p95"]), (300, 435))

    def test_graph_build_is_reported_apart_and_spread(self):
        result, _ = run(build={"beta": {"cost_usd": 10.0, "seconds": 50, "input_tokens": 5000}})
        beta = result["arms"]["beta"]
        self.assertEqual(beta["build"]["spread_over"], 5)
        self.assertEqual(beta["build"]["per_question"], {"cost_usd": 2.0, "latency_ms": 10000.0, "input_tokens": 1000.0})
        c = beta["overall"]["cost"]
        self.assertAlmostEqual(c["cost_usd"]["mean"], 0.02)  # the answer cost is left as it was
        self.assertAlmostEqual(c["cost_usd"]["mean_with_build"], 2.02)
        self.assertAlmostEqual(c["latency_ms"]["mean_with_build"], 300 + 10000)
        self.assertAlmostEqual(c["input_tokens"]["mean_with_build"], 2500 + 1000)
        self.assertNotIn("mean_with_build", c["output_tokens"])
        self.assertNotIn("build", result["arms"]["alpha"])
        self.assertNotIn("mean_with_build", result["arms"]["alpha"]["overall"]["cost"]["cost_usd"])
        self.assertAlmostEqual(beta["by"]["sector"]["Energy"]["cost"]["cost_usd"]["mean_with_build"], 2.02)

    def test_spread_over_is_explicit(self):
        result, _ = run(build={"beta": {"cost_usd": 10.0}}, spread_over=1000)
        self.assertAlmostEqual(result["arms"]["beta"]["overall"]["cost"]["cost_usd"]["mean_with_build"], 0.03)
        with self.assertRaisesRegex(S.ScoreError, "build fields"):
            run(build={"beta": {"dollars": 1.0}})
        with self.assertRaisesRegex(S.ScoreError, "not among the scored arms"):
            run(build={"gamma": {"cost_usd": 1.0}})


class Breakdowns(Fixture):
    def test_groups(self):
        by = run()[0]["arms"]["alpha"]["by"]
        self.assertEqual({d: {g: s["n"] for g, s in groups.items()} for d, groups in by.items()},
                         {"question_type": {"qualitative": 2, "quantitative": 3},
                          "hop_count": {"2": 3, "3": 2},
                          "topology": {"cross_company": 2, "cross_year": 1, "intra_doc": 2},
                          "sector": {"Consumer Discretionary": 1, "Energy": 1, "Mixed": 1, "Utilities": 2},
                          "label_status": {"correct": 3, "disney_2023_2024": 1, "seven_2022": 1}})
        self.assertMean(by["topology"]["cross_company"], "recall", 0.5)
        self.assertMean(by["hop_count"]["3"], "mrr", 0.25)
        self.assertMean(by["sector"]["Utilities"], "miss_wrong_fiscal_year", 1 / 3)

    def test_a_question_across_two_sectors_is_mixed(self):
        self.assertEqual(run()[1]["alpha"][D]["sector"], "Mixed")

    def test_intervals(self):
        o = run()[0]["arms"]["alpha"]["overall"]["metrics"]
        self.assertEqual(o["chain"]["ci95"], S.wilson(1, 5))
        lo, hi = o["recall"]["ci95"]
        self.assertTrue(0.0 <= lo <= o["recall"]["mean"] <= hi <= 1.0)
        one = run()[0]["arms"]["alpha"]["by"]["topology"]["cross_year"]["metrics"]
        self.assertIsNone(one["recall"]["ci95"])           # one question: no interval for a mean
        self.assertEqual(one["chain"]["ci95"], S.wilson(0, 1))


class PairedComparisons(Fixture):
    def test_alpha_against_beta(self):
        result, _ = run()
        self.assertEqual([(p["a"], p["b"]) for p in result["paired"]], [("alpha", "beta")])
        m = result["paired"][0]["overall"]["metrics"]["recall"]
        self.assertAlmostEqual(m["mean_diff"], (0 - 2 / 3 + 0 - 0.5 + 0) / 5, places=5)
        self.assertEqual((m["a_higher"], m["tied"], m["b_higher"]), (0, 3, 2))
        self.assertEqual((m["p"], m["verdict"]), (0.5, "tie"))  # two non-zero differences, both one way

    def test_missing_question_counts_against_the_arm(self):
        """Beta has no record for E. It is compared as an empty retrieval, not dropped."""
        result, rows = run()
        self.assertEqual(result["paired"][0]["overall"]["n"], 5)
        self.assertEqual(result["paired"][0]["overall"]["cost"]["n"], 4)  # cost: only where both answered
        self.assertAlmostEqual(result["paired"][0]["overall"]["cost"]["cost_usd"]["mean_diff"], 0.005)
        self.assertFalse(rows["beta"][E]["present"])

    def test_identical_arms_tie_on_everything(self):
        lines = (RESULTS / "alpha" / "answers.jsonl").read_text().replace('"arm": "alpha"', '"arm": "twin"')
        shutil.copytree(RESULTS / "alpha", self.tmp / "alpha")
        results = self.write("twin", lines.splitlines())
        pair = run(arms=["alpha", "twin"], results=results)[0]["paired"][0]
        for name, m in {**pair["overall"]["metrics"], **{f: pair["overall"]["cost"][f] for f in S.COST_FIELDS}}.items():
            self.assertEqual((m["mean_diff"], m["p"], m["tied"], m["verdict"]), (0, 1.0, 5, "tie"), name)

    def test_chosen_pairs_and_order(self):
        result, _ = run(pairs=[("beta", "alpha")])
        m = result["paired"][0]["overall"]["metrics"]["recall"]
        self.assertGreater(m["mean_diff"], 0)
        self.assertEqual((m["a_higher"], m["b_higher"]), (2, 0))
        with self.assertRaisesRegex(S.ScoreError, "not among the scored arms"):
            run(pairs=[("alpha", "gamma")])

    def test_a_clear_difference_is_not_a_tie(self):
        m = S.paired([1.0] * 30 + [0.0] * 10, [0.0] * 40)
        self.assertEqual((m["verdict"], m["a_higher"], m["tied"]), ("a_higher", 30, 10))
        self.assertLess(m["p"], 0.001)
        self.assertEqual(S.paired([0.0] * 40, [1.0] * 30 + [0.0] * 10)["verdict"], "b_higher")


class SavedPaths(Fixture):
    """A saved result must not carry an absolute path: it would expose the home directory of whoever ran it."""

    def test_answers_path_inside_the_repository_is_relative_to_it(self):
        result, _ = run()
        self.assertEqual(result["arms"]["alpha"]["answers"], "evaluation/finmultihopqa/fixtures/results/alpha/answers.jsonl")

    def test_answers_path_outside_the_repository_keeps_its_last_three_parts(self):
        shutil.copytree(RESULTS, self.tmp / "runs")
        result, _ = run(results=self.tmp / "runs")
        self.assertEqual(result["arms"]["beta"]["answers"], "runs/beta/answers.jsonl")

    def test_nothing_saved_is_an_absolute_path(self):
        shutil.copytree(RESULTS, self.tmp / "runs")
        out, rows = self.tmp / "scores.json", self.tmp / "rows.jsonl"
        for results in (RESULTS, self.tmp / "runs"):
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                code = S.main(["--split", "retrieval", "alpha", "beta", "--results-dir", str(results),
                               "--frozen-dir", str(FROZEN), "--out", str(out), "--per-question", str(rows)])
            self.assertEqual(code, 0)
            for arm in json.loads(out.read_text())["arms"].values():
                self.assertFalse(Path(arm["answers"]).is_absolute(), arm["answers"])
            for written in (printed.getvalue(), out.read_text(), rows.read_text()):
                for private in (str(Path.home()), str(S.ROOT), str(self.tmp.resolve()), str(self.tmp)):
                    self.assertNotIn(private, written)


class Populations(Fixture):
    def test_missing_question(self):
        result, _ = run()
        beta = result["arms"]["beta"]
        self.assertEqual((beta["records"], beta["missing"], beta["complete"]), (4, 1, False))
        self.assertEqual(beta["overall"]["n"], 5)
        self.assertMean(beta["overall"], "recall", (1 + 1 + 0 + 0.5 + 0) / 5)
        self.assertMean(beta["overall"], "outcome_missing_evidence", 0.2)
        self.assertTrue(result["arms"]["alpha"]["complete"])
        with self.assertRaisesRegex(S.ScoreError, "1 of 5 retrieval questions have no record"):
            run(require_complete=True)

    def test_test_split_scores_its_own_questions_only(self):
        result, _ = run(split="test", arms=["alpha"])
        alpha = result["arms"]["alpha"]
        self.assertEqual((result["questions"], alpha["records"], alpha["ignored_outside_split"]), (2, 2, 3))
        self.assertMean(alpha["overall"], "recall", 0.5)

    def test_refuses_tuning_questions_in_a_reported_score(self):
        results = self.write("alpha", [record("alpha", A), record("alpha", F)])
        for split in ("retrieval", "test"):
            with self.assertRaisesRegex(S.ScoreError, "refusing to mix dev questions"):
                run(split=split, arms=["alpha"], results=results)

    def test_refuses_reported_questions_in_a_tuning_score(self):
        results = self.write("alpha", [record("alpha", F)])
        self.assertEqual(run(split="dev", arms=["alpha"], results=results)[0]["questions"], 1)
        results = self.write("alpha", [record("alpha", F), record("alpha", A)])
        with self.assertRaisesRegex(S.ScoreError, "refusing to mix retrieval questions"):
            run(split="dev", arms=["alpha"], results=results)

    def test_refuses_records_that_break_the_contract(self):
        cases = {"is not in the frozen slice": [record("alpha", "qualitative_2hop_intra_doc-99999")],
                 "second record": [record("alpha", A), record("alpha", A)],
                 "expected 'finmultihopqa', 'alpha'": [record("beta", A)],
                 "expected 'finmultihopqa', 'alpha' ": [record("alpha", A, dataset="finrate")],
                 "passage_ids must be a list": [record("alpha", A, passage_ids="COP_10k_2023.pdf|page_1|chunk_1")],
                 "cost_usd must be a number": [record("alpha", A, cost_usd=-1)],
                 "latency_ms must be a number": [record("alpha", A, latency_ms=None)],
                 "input_tokens must be a number": [record("alpha", A, input_tokens=...)],
                 "not JSON": ["{not json"]}
        for message, records in cases.items():
            with self.assertRaisesRegex(S.ScoreError, message.strip()):
                run(arms=["alpha"], results=self.write("alpha", records))

    def test_refuses_what_it_cannot_identify(self):
        with self.assertRaisesRegex(S.ScoreError, "no answers file"):
            run(arms=["nobody"])
        with self.assertRaisesRegex(S.ScoreError, "split must be one of"):
            run(split="all")
        with self.assertRaisesRegex(S.ScoreError, "name each arm once"):
            run(arms=["alpha", "alpha"])


class LineBreaks(Fixture):
    """A record ends at a newline and nowhere else. str.splitlines() would also end it at U+2028, U+2029,
    U+0085 and form feed, which a writer using ensure_ascii=False leaves unescaped inside a string."""

    ODD = "\u2028 line separator, \u2029 paragraph separator, \x85 next line, \x0c form feed"

    def write_raw(self, arm, records):
        (self.tmp / arm).mkdir(exist_ok=True)
        (self.tmp / arm / "answers.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
        text = (self.tmp / arm / "answers.jsonl").read_text()
        self.assertGreater(len(text.splitlines()), text.count("\n"))      # the file really would be cut by splitlines()
        return self.tmp

    def test_an_answer_with_those_characters_is_one_record(self):
        gold = json.loads((FROZEN / "gold_passages.json").read_text())
        records = [record("alpha", q, answer=f"Text with {self.ODD}.", explanation=self.ODD, passage_ids=gold[q], citations=gold[q])
                   for q in (A, B, C, D, E)]
        result, _ = run(arms=["alpha"], results=self.write_raw("alpha", records))
        alpha = result["arms"]["alpha"]
        self.assertEqual((alpha["records"], alpha["missing"]), (5, 0))
        self.assertMean(alpha["overall"], "recall", 1.0)
        self.assertMean(alpha["overall"], "citation_recall", 1.0)

    def test_a_refusal_names_the_line_counted_by_newlines(self):
        records = [record("alpha", A, answer=self.ODD), record("alpha", B, answer=self.ODD), record("alpha", F)]
        with self.assertRaisesRegex(S.ScoreError, r"answers\.jsonl:3: .*refusing to mix dev questions"):
            run(arms=["alpha"], results=self.write_raw("alpha", records))


def differences(expected, actual, path=""):
    """Paths at which `actual` lacks or changes something `expected` holds. Additions in `actual` are fine."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [path]
        return [d for key in expected for d in (differences(expected[key], actual[key], f"{path}/{key}") if key in actual else [f"{path}/{key} missing"])]
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [path]
        return [d for i, (e, a) in enumerate(zip(expected, actual)) for d in differences(e, a, f"{path}[{i}]")]
    return [] if type(expected) is type(actual) and expected == actual else [f"{path}: {expected!r} -> {actual!r}"]


class StrictFiguresUnchanged(Fixture):
    """fixtures/expected holds the scorer's whole output on the fixtures from before the twin-aware figures
    and the label-status breakdown were added. Everything in those files must still come out the same, to
    the last digit: later additions may add keys, never change one."""

    EXPECTED = HERE / "fixtures" / "expected"

    def check(self, name, *args, **kwargs):
        expected = json.loads((self.EXPECTED / name).read_text())
        result, _ = run(*args, **kwargs)
        actual = json.loads(json.dumps(result))
        self.assertEqual(differences(expected, actual), [])
        return expected, actual

    def test_reported_split_two_arms(self):
        expected, actual = self.check("strict_retrieval.json")
        self.assertEqual(expected["arms"]["alpha"]["overall"]["metrics"]["recall"], actual["arms"]["alpha"]["overall"]["metrics"]["recall"])
        self.assertGreater(len(json.dumps(expected)), 40_000)             # the comparison covers every breakdown and paired figure

    def test_test_split(self):
        self.check("strict_test.json", split="test", arms=["alpha"])

    def test_retrieval_only_other_cutoff_build_and_pair(self):
        self.check("strict_retrieval_only_k5.json", k=5, retrieval_only=True, build={"beta": {"cost_usd": 10.0, "seconds": 50.0}},
                   pairs=[("beta", "alpha")])

    def test_the_check_itself_notices_a_change(self):
        expected = json.loads((self.EXPECTED / "strict_test.json").read_text())
        changed = json.loads(json.dumps(expected))
        changed["arms"]["alpha"]["overall"]["metrics"]["recall"]["mean"] += 1e-6
        self.assertEqual(len(differences(expected, changed)), 1)
        del changed["arms"]["alpha"]["overall"]["metrics"]["mrr"]
        self.assertEqual(len(differences(expected, changed)), 2)
        self.assertEqual(differences(expected, {**expected, "something_new": 1}), [])

    def test_strict_figures_ignore_the_twin_map(self):
        """With a twin map that does pair fixture passages, every strict figure is still the same."""
        twins = self.tmp / "twins.json"
        twins.write_text(json.dumps({"pairs": [["DIS_10k_2023.pdf|page_3|chunk_1", "DIS_10k_2024.pdf|page_3|chunk_1"]]}))
        expected = json.loads((self.EXPECTED / "strict_retrieval.json").read_text())
        result, _ = run(twins_path=twins)
        self.assertEqual(differences(expected, json.loads(json.dumps(result))), [])


class TwinAware(Fixture):
    """Twin-aware recall and whole chain sit beside the strict figures. A passage counts for its twin, and
    nothing else is a twin: not a near-empty passage, not the same words in another filing."""

    FIRST, SECOND = "DIS_10k_2023.pdf|page_3|chunk_1", "DIS_10k_2024.pdf|page_3|chunk_1"
    GM = "GM_10k_2023.pdf|page_4|chunk_1"      # D's gold is FIRST and GM

    def setUp(self):
        super().setUp()
        self.twins = self.tmp / "twins.json"
        self.twins.write_text(json.dumps({"pairs": [[self.FIRST, self.SECOND]]}))

    def values(self, question, passage_ids, gold=None, twins=True):
        gold = gold or json.loads((FROZEN / "gold_passages.json").read_text())[question]
        return S.score_question(question, gold, record("x", question, passage_ids=passage_ids),
                                twins=S.load_twins(self.twins) if twins else None)["values"]

    def test_a_retrieved_twin_counts_for_the_gold_passage(self):
        v = self.values(D, [self.SECOND, self.GM])
        self.assertEqual((v["recall"], v["chain"]), (0.5, 0.0))             # strict: the gold id itself was not retrieved
        self.assertEqual((v["recall_twin"], v["chain_twin"]), (1.0, 1.0))
        self.assertEqual(v["outcome_incomplete_chain"], 1.0)                # outcomes stay strict

    def test_gold_holding_both_twins_needs_only_one(self):
        v = self.values(C, [self.SECOND], gold=[self.FIRST, self.SECOND])
        self.assertEqual((v["recall"], v["chain"]), (0.5, 0.0))
        self.assertEqual((v["recall_twin"], v["chain_twin"]), (1.0, 1.0))
        v = self.values(C, [], gold=[self.FIRST, self.SECOND])
        self.assertEqual((v["recall_twin"], v["chain_twin"]), (0.0, 0.0))

    def test_without_twins_in_play_the_two_agree(self):
        _, rows = run()                                                     # the real map: no fixture passage is in it
        for arm in rows:
            for q, row in rows[arm].items():
                self.assertEqual((row["values"]["recall_twin"], row["values"]["chain_twin"]), (row["values"]["recall"], row["values"]["chain"]), (arm, q))
        v = self.values(D, [self.SECOND, self.GM], twins=False)
        self.assertEqual((v["recall_twin"], v["chain_twin"]), (0.5, 0.0))

    def test_the_same_position_in_another_year_is_not_a_twin(self):
        v = self.values(D, ["DIS_10k_2022.pdf|page_3|chunk_1", self.GM])
        self.assertEqual((v["recall_twin"], v["chain_twin"]), (0.5, 0.0))

    def test_twin_aware_is_never_below_strict(self):
        result, rows = run(twins_path=self.twins)
        for arm in rows:
            for row in rows[arm].values():
                self.assertGreaterEqual(row["values"]["recall_twin"], row["values"]["recall"])
                self.assertGreaterEqual(row["values"]["chain_twin"], row["values"]["chain"])
        self.assertEqual(result["twins"]["pairs"], 1)

    def test_summaries_breakdowns_and_paired_comparisons_carry_them(self):
        answers = [record("gamma", D, passage_ids=[self.SECOND, self.GM], citations=[self.GM])]
        shutil.copytree(RESULTS / "alpha", self.tmp / "alpha")
        result, _ = run(arms=["gamma", "alpha"], results=self.write("gamma", answers), twins_path=self.twins)
        gamma = result["arms"]["gamma"]
        self.assertMean(gamma["overall"], "recall", 0.5 / 5)
        self.assertMean(gamma["overall"], "recall_twin", 1.0 / 5)
        self.assertEqual(gamma["overall"]["metrics"]["chain_twin"], {"mean": 0.2, "ci95": S.wilson(1, 5)})
        disney = gamma["by"]["label_status"]["disney_2023_2024"]
        self.assertEqual((disney["n"], disney["metrics"]["recall"]["mean"], disney["metrics"]["recall_twin"]["mean"]), (1, 0.5, 1.0))
        paired = result["paired"][0]
        self.assertEqual(paired["overall"]["metrics"]["chain_twin"]["a_higher"], 1)      # gamma completes D twin-aware; alpha does not
        self.assertEqual(paired["by"]["label_status"]["disney_2023_2024"]["metrics"]["recall_twin"]["mean_diff"], 1.0)
        self.assertEqual(set(paired["by"]["label_status"]), {"correct", "disney_2023_2024", "seven_2022"})

    def test_only_same_filing_pairs_are_accepted(self):
        bad = {"another filing of the company": [["COP_10k_2023.pdf|page_1|chunk_1", "COP_10k_2024.pdf|page_1|chunk_1"]],
               "two passages of one file": [[self.FIRST, "DIS_10k_2023.pdf|page_9|chunk_1"]],
               "a passage in two pairs": [[self.FIRST, self.SECOND], [self.FIRST, "DIS_10k_2024.pdf|page_9|chunk_1"]],
               "three in a group": [[self.FIRST, self.SECOND, "DIS_10k_2024.pdf|page_9|chunk_1"]],
               "not a list": "DIS"}
        for why, pairs in bad.items():
            self.twins.write_text(json.dumps({"pairs": pairs}))
            with self.assertRaisesRegex(S.ScoreError, "not a twin map", msg=why):
                S.load_twins(self.twins)
        with self.assertRaisesRegex(S.ScoreError, "cannot read"):
            run(twins_path=self.tmp / "no_such_file.json")

    def test_the_committed_map(self):
        stands_for = S.load_twins()
        self.assertEqual(len(stands_for), 50)                               # 25 pairs
        self.assertEqual({p.split("|")[0] for p in stands_for}, set(S.SAME_FILING))
        self.assertTrue(all(p.split("|", 1)[1] == stands_for[p].split("|", 1)[1] for p in stands_for))   # same page and chunk


class LabelStatus(Fixture):
    def test_groups(self):
        status = lambda *files: S.label_status([f"{f}|page_1|chunk_1" for f in files])
        self.assertEqual(status("COP_10k_2023.pdf", "XOM_10k_2024.pdf", "DIS_10k_2022.pdf"), "correct")
        for ticker in S.SHIFTED_2022:
            self.assertEqual(status(f"{ticker}_10k_2022.pdf", f"{ticker}_10k_2023.pdf"), "seven_2022")
        self.assertEqual((status("DIS_10k_2023.pdf"), status("DIS_10k_2024.pdf", "DIS_10k_2022.pdf")), ("disney_2023_2024",) * 2)
        self.assertEqual(status("DIS_10k_2024.pdf", "GM_10k_2022.pdf"), "both")

    def test_breakdown_has_intervals_like_the_others(self):
        by = run()[0]["arms"]["alpha"]["by"]["label_status"]
        self.assertEqual({g: s["n"] for g, s in by.items()}, {"correct": 3, "disney_2023_2024": 1, "seven_2022": 1})
        self.assertMean(by["correct"], "recall", 1 / 3)                      # A complete, C and E nothing
        self.assertMean(by["seven_2022"], "miss_wrong_fiscal_year", 2 / 3)   # B: two of three gold in other filings of the company
        self.assertEqual(by["correct"]["metrics"]["chain"]["ci95"], S.wilson(1, 3))
        self.assertIn("cost", by["seven_2022"])

    def test_the_frozen_slice(self):
        counts = {}
        for split in S.SPLITS:
            ids, gold, _ = S.load_population(split)
            counts[split] = dict(sorted(Counter(S.label_status(gold[q]) for q in ids).items()))
        self.assertEqual(counts, {"dev": {"correct": 50, "disney_2023_2024": 4, "seven_2022": 36},
                                  "retrieval": {"correct": 941, "disney_2023_2024": 133, "seven_2022": 874},
                                  "test": {"correct": 186, "disney_2023_2024": 14, "seven_2022": 160}})


class Wording(Fixture):
    def test_report_says_another_filing_not_wrong_fiscal_year(self):
        text = S.render(run()[0])
        self.assertIn("right company, another filing 0.0%", text)            # alpha's outcome line
        self.assertIn("right company, another filing 13.3%", text)           # alpha's missed-passage line
        self.assertNotIn("wrong fiscal year", text)
        self.assertIn("twin-aware, beside the strict figures above", text)
        self.assertIn("label_status=seven_2022", text)
        self.assertIn("are strict: scored against the frozen gold passage ids. They are the headline.", text)

    def test_keys_keep_their_names(self):
        metrics = run()[0]["arms"]["alpha"]["overall"]["metrics"]
        self.assertIn("outcome_wrong_fiscal_year", metrics)
        self.assertIn("miss_wrong_fiscal_year", metrics)


class PairedBootstrap(Fixture):
    """Between two arms, each paired figure also gets a percentile interval from resampling the questions.
    The seed is fixed, so the interval is the same on every run."""

    def test_every_paired_figure_has_one_and_it_is_the_same_on_every_run(self):
        first, second = run()[0], run()[0]
        self.assertEqual(first["bootstrap"], {"method": "paired percentile bootstrap over questions", "reps": 2000, "seed": 20261213})
        overall = first["paired"][0]["overall"]
        for name, m in {**overall["metrics"], **{f: overall["cost"][f] for f in S.COST_FIELDS}}.items():
            low, high = m["bootstrap_ci95"]
            self.assertLessEqual(low, high, name)
        self.assertEqual(json.dumps(first["paired"]), json.dumps(second["paired"]))
        recall = overall["metrics"]["recall"]
        self.assertTrue(recall["bootstrap_ci95"][0] <= recall["mean_diff"] <= recall["bootstrap_ci95"][1])
        self.assertIn("bootstrap_ci95", first["paired"][0]["by"]["topology"]["cross_company"]["metrics"]["recall"])

    def test_another_seed_gives_other_resamples_and_no_reps_leaves_it_out(self):
        default, other = run()[0]["paired"][0]["overall"]["metrics"], run(seed=7)[0]["paired"][0]["overall"]["metrics"]
        self.assertNotEqual([m["bootstrap_ci95"] for m in default.values()], [m["bootstrap_ci95"] for m in other.values()])
        self.assertEqual([m["mean_diff"] for m in default.values()], [m["mean_diff"] for m in other.values()])
        off = run(bootstrap_reps=0)[0]
        self.assertEqual(off["bootstrap"]["reps"], 0)
        self.assertNotIn("bootstrap_ci95", off["paired"][0]["overall"]["metrics"]["recall"])
        self.assertIn("Paired bootstrap: off.", S.render(off))

    def test_interval_properties(self):
        self.assertEqual(S.bootstrap_ci([0.0] * 30, 500, "s"), [0, 0])                    # identical arms: no spread
        self.assertEqual(S.bootstrap_ci([0.25] * 30, 500, "s"), [0.25, 0.25])
        self.assertIsNone(S.bootstrap_ci([1.0], 500, "s"))                                # one question: no interval
        self.assertIsNone(S.bootstrap_ci([1.0, 0.0], 0, "s"))
        self.assertEqual(S.bootstrap_ci([1.0, 0.0, 1.0, 1.0], 300, "s"), S.bootstrap_ci([1.0, 0.0, 1.0, 1.0], 300, "s"))
        low, high = S.bootstrap_ci([1.0] * 30 + [0.0] * 10, 2000, "s")                     # mean 0.75, standard error about 0.068
        self.assertTrue(0.58 < low < 0.66 and 0.84 < high < 0.92, (low, high))
        low, high = S.bootstrap_ci([-1.0] * 5 + [0.0] * 30 + [1.0] * 5, 2000, "s")         # centred on zero
        self.assertTrue(low < 0 < high and abs(low + high) < 0.06, (low, high))

    def test_both_ways_of_drawing_a_resample_agree(self):
        """Counts per value (few distinct differences) and question by question (many) are one distribution."""
        d = [-1.0] * 40 + [0.0] * 120 + [0.5] * 30 + [1.0] * 60
        by_counts = S.bootstrap_ci(d, 4000, "s")
        original = S.DISCRETE_MAX
        S.DISCRETE_MAX = 0
        try:
            one_by_one = S.bootstrap_ci(d, 4000, "s")
        finally:
            S.DISCRETE_MAX = original
        self.assertNotEqual(by_counts, one_by_one)                                         # different draws ...
        for a, b in zip(by_counts, one_by_one):
            self.assertAlmostEqual(a, b, delta=0.012)                                      # ... of the same interval
        many = [i / 200 for i in range(200)]                                               # 200 distinct values: drawn one by one
        low, high = S.bootstrap_ci(many, 1000, "s")
        self.assertTrue(0.44 < low < 0.48 and 0.52 < high < 0.56, (low, high))

    def test_paired_agrees_with_the_t_interval_on_a_large_sample(self):
        a = [1.0] * 120 + [0.0] * 80
        b = [1.0] * 90 + [0.0] * 110
        m = S.paired(a, b, 2000, "s")
        self.assertAlmostEqual(m["mean_diff"], 0.15)
        for boot, t in zip(m["bootstrap_ci95"], m["ci95"]):
            self.assertAlmostEqual(boot, t, delta=0.02)
        self.assertEqual(S.paired(a, b)["mean_diff"], m["mean_diff"])                      # without reps nothing else changes
        self.assertNotIn("bootstrap_ci95", S.paired(a, b))

    def test_the_report_shows_it(self):
        text = S.render(run()[0])
        self.assertIn("paired bootstrap 95%", text)
        self.assertIn("Paired bootstrap: 2,000 resamples of the questions, seed 20261213", text)


class Failures(Fixture):
    """Failures by cause and by question type. What needs a judge's reading of the answer is marked, not guessed."""

    CAUSES = ["wrong_company", "wrong_year", "missing_evidence", "incomplete_chain"]

    def test_retrieval_failures_by_cause_and_question_type(self):
        f = run()[0]["arms"]["alpha"]["failures"]["retrieval"]      # A complete, B incomplete, C empty, D other company, E rank 11
        self.assertEqual((f["questions"], f["failed"]), (5, 4))
        self.assertEqual(f["by_cause"], {"wrong_company": 1, "wrong_year": 0, "missing_evidence": 2, "incomplete_chain": 1})
        self.assertEqual(list(f["by_cause"]), self.CAUSES)
        self.assertEqual(f["by_question_type"], {
            "qualitative": {"questions": 2, "failed": 1, "by_cause": {"wrong_company": 0, "wrong_year": 0, "missing_evidence": 1, "incomplete_chain": 0}},
            "quantitative": {"questions": 3, "failed": 3, "by_cause": {"wrong_company": 1, "wrong_year": 0, "missing_evidence": 1, "incomplete_chain": 1}}})
        beta = run()[0]["arms"]["beta"]["failures"]["retrieval"]   # C right company another filing; D incomplete; E no record
        self.assertEqual((beta["failed"], beta["by_cause"]), (3, {"wrong_company": 0, "wrong_year": 1, "missing_evidence": 1, "incomplete_chain": 1}))

    def test_counts_agree_with_the_outcome_shares(self):
        result, _ = run()
        for arm in ("alpha", "beta"):
            metrics, f = result["arms"][arm]["overall"]["metrics"], result["arms"][arm]["failures"]["retrieval"]
            self.assertAlmostEqual(f["by_cause"]["wrong_year"] / 5, metrics["outcome_wrong_fiscal_year"]["mean"])
            self.assertAlmostEqual(f["by_cause"]["incomplete_chain"] / 5, metrics["outcome_incomplete_chain"]["mean"])
            self.assertAlmostEqual(f["failed"] / 5, 1 - metrics["chain"]["mean"])

    def test_what_needs_the_judge_is_marked_and_not_counted(self):
        f = run()[0]["arms"]["alpha"]["failures"]
        self.assertEqual(set(f["judge_dependent"]), {"incompatible_definition", "calculation_error", "status"})
        self.assertIsNone(f["judge_dependent"]["incompatible_definition"])
        self.assertIsNone(f["judge_dependent"]["calculation_error"])
        self.assertTrue(f["judge_dependent"]["status"].startswith("judge-dependent"))
        self.assertTrue(f["answers"]["status"].startswith("not judged"))
        text = S.render(run()[0])
        self.assertIn("failures, answers: not judged", text)
        self.assertIn("judge-dependent, not counted: incompatible definition, calculation error", text)
        self.assertIn("failures, retrieval (the whole chain is not in the first 10): 4 of 5 (wrong company 1, wrong year (right company, another filing) 0", text)

    def test_answer_failures_use_the_labels_when_there_are_some(self):
        """Labels: A Correct, B Partial, C Incorrect, D Correct, E Incorrect. A's chain is complete; D's is not."""
        records = {r["question_id"]: r for r in map(json.loads, (RESULTS / "alpha" / "answers.jsonl").read_text().splitlines())}
        verdicts = {A: ("Correct", 10), B: ("Partial", 5), C: ("Incorrect", 0), D: ("Correct", 10), E: ("Incorrect", 0)}
        judge = {"model": "made-up", "prompt_sha256": "0" * 64, "split": "retrieval", "seed": 1, "source_sha256": "1" * 64}
        labels = self.tmp / "labels" / "alpha"
        labels.mkdir(parents=True)
        (labels / "retrieval.json").write_text(json.dumps({"judge": judge, "arm": "alpha", "answers_sha256": S.answers_hash(records),
                                                           "labels": {q: {"label": l, "score": s} for q, (l, s) in verdicts.items()}}))
        result, _ = run(arms=["alpha"], labels_dir=self.tmp / "labels")
        f = result["arms"]["alpha"]["failures"]
        self.assertEqual((f["answers"]["questions"], f["answers"]["failed"]), (5, 3))
        self.assertEqual(f["answers"]["by_cause"], {"wrong_company": 0, "wrong_year": 0, "missing_evidence": 2, "incomplete_chain": 1,
                                                    "evidence_complete": 0})
        self.assertEqual(f["answers"]["by_question_type"]["qualitative"]["failed"], 1)
        self.assertEqual(f["retrieval"]["failed"], 4)               # unchanged by the labels
        self.assertIsNone(f["judge_dependent"]["calculation_error"])   # still not counted: the labels name no cause
        verdicts[A] = ("Incorrect", 0)                              # a wrong answer with the whole chain in hand
        (labels / "retrieval.json").write_text(json.dumps({"judge": judge, "arm": "alpha", "answers_sha256": S.answers_hash(records),
                                                           "labels": {q: {"label": l, "score": s} for q, (l, s) in verdicts.items()}}))
        f = run(arms=["alpha"], labels_dir=self.tmp / "labels")[0]["arms"]["alpha"]["failures"]["answers"]
        self.assertEqual((f["failed"], f["by_cause"]["evidence_complete"]), (4, 1))
        self.assertIn("failures, answers (not judged Correct): 4 of 5", S.render(run(arms=["alpha"], labels_dir=self.tmp / "labels")[0]))


class Statistics(unittest.TestCase):
    def test_wilson(self):
        self.assertEqual(S.wilson(0, 10), [0.0, 0.277533])
        lo, hi = S.wilson(5, 10)
        self.assertAlmostEqual(lo + hi, 1.0, places=5)
        self.assertAlmostEqual(lo, 0.236593, places=5)

    def test_t_critical(self):
        for df, exact in {3: 3.182, 4: 2.776, 9: 2.262, 30: 2.042, 1000: 1.962}.items():
            self.assertAlmostEqual(S.t_critical(df), exact, delta=0.02, msg=df)

    def test_mean_interval(self):
        lo, hi = S.mean_ci([1.0, 2.0, 3.0, 4.0, 5.0])   # mean 3, sd 1.5811, t(4) = 2.776
        self.assertAlmostEqual(lo, 3 - 2.776 * 1.5811 / 5 ** 0.5, delta=0.01)
        self.assertAlmostEqual(hi, 3 + 2.776 * 1.5811 / 5 ** 0.5, delta=0.01)
        self.assertIsNone(S.mean_ci([1.0]))
        self.assertEqual(S.mean_ci([0.0, 1.0], 0.0, 1.0), [0.0, 1.0])

    def test_quantiles(self):
        xs = list(range(1, 101))
        self.assertEqual((S.quantile(xs, 0.5), S.quantile([7], 0.95)), (50.5, 7))
        self.assertAlmostEqual(S.quantile(xs, 0.95), 95.05)
        self.assertEqual(S.quantile_ci(xs, 0.5), [40, 61])
        self.assertEqual(S.quantile_ci(xs, 0.95), [90, 100])
        self.assertEqual(S.quantile_ci([1, 2, 3], 0.95), [2, None])  # too few values to bound p95 from above
        self.assertEqual(S.quantile_ci(list(range(1, 72)), 0.95)[1], None)
        self.assertEqual(S.quantile_ci(list(range(1, 73)), 0.95), [64, 72])  # 72 values: the first that can

    def test_sign_flip_test(self):
        self.assertEqual(S.sign_flip_p([]), 1.0)
        self.assertEqual(S.sign_flip_p([0.0, 0.0]), 1.0)
        self.assertEqual(S.sign_flip_p([1, 1, 1]), 0.25)
        self.assertEqual(S.sign_flip_p([1, -1]), 1.0)
        self.assertEqual(S.sign_flip_p([1] * 5 + [-1]), 14 / 64)        # McNemar exact, 5 against 1
        self.assertAlmostEqual(S.sign_flip_p([0.5, 0.25, -0.125]), 0.5)  # |sum| >= 0.625 in 4 of 8 flips
        self.assertAlmostEqual(S.sign_flip_p([1] * 50 + [-1] * 50), 1.0)
        self.assertAlmostEqual(S.sign_flip_p([1] * 60 + [-1] * 40), 0.0455, places=3)  # z = 2
        exact, normal = S.sign_flip_p([1] * 12 + [-1] * 3), S.sign_flip_p([1] * 13 + [-1] * 3)
        self.assertAlmostEqual(exact, 0.0352, places=3)                  # exact binomial, 12 against 3
        self.assertAlmostEqual(normal, 0.0124, places=3)                 # normal approximation above 15


class CommandLine(Fixture):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = S.main([*args, "--results-dir", str(RESULTS), "--frozen-dir", str(FROZEN)])
        return code, out.getvalue(), err.getvalue()

    def test_report_and_files(self):
        out_path, rows_path = self.tmp / "scores.json", self.tmp / "rows.jsonl"
        code, text, _ = self.call("--split", "retrieval", "alpha", "beta", "--out", str(out_path),
                                  "--per-question", str(rows_path), "--build", "beta:cost_usd=10,seconds=50")
        self.assertEqual(code, 0)
        self.assertIn("Split: retrieval (reported questions), 5 questions", text)
        self.assertIn("1 MISSING", text)
        self.assertIn("alpha minus beta", text)
        saved = json.loads(out_path.read_text())
        self.assertEqual((saved["split"], saved["population"]), ("retrieval", "reported questions"))
        self.assertEqual(saved["arms"]["beta"]["build"]["cost_usd"], 10.0)
        rows = [json.loads(line) for line in rows_path.read_text().splitlines()]
        self.assertEqual(len(rows), 10)
        self.assertEqual({r["split"] for r in rows}, {"retrieval"})

    def test_nothing_written_names_a_gold_passage(self):
        out_path, rows_path = self.tmp / "scores.json", self.tmp / "rows.jsonl"
        code, text, _ = self.call("--split", "retrieval", "alpha", "beta", "--out", str(out_path),
                                  "--per-question", str(rows_path))
        for written in (text, out_path.read_text(), rows_path.read_text()):
            self.assertNotIn("|page_", written)

    def test_refusal_exits_2_and_reports_nothing(self):
        code, text, err = self.call("--split", "dev", "alpha")
        self.assertEqual((code, text), (2, ""))
        self.assertIn("refused:", err)
        self.assertIn("refusing to mix retrieval questions into a dev score", err)

    def test_split_has_no_default(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            S.main(["alpha"])


class RealFrozenSlice(unittest.TestCase):
    """The committed slice, read the way the scorer reads it. No answers are involved."""

    def test_populations(self):
        sizes = {}
        for split in S.SPLITS:
            ids, gold, _ = S.load_population(split)
            sizes[split] = len(ids)
            feats = [S.features(q, gold[q]) for q in ids]
            self.assertEqual({f["question_type"] for f in feats}, {"qualitative", "quantitative"})
            self.assertEqual({f["hop_count"] for f in feats}, {"2", "3"})
            self.assertEqual({f["topology"] for f in feats}, {"cross_company", "cross_year", "intra_doc"})
            self.assertLessEqual({f["sector"] for f in feats}, set(S.SECTOR.values()) | {"Mixed"})
        self.assertEqual(sizes, {"dev": 90, "retrieval": 1948, "test": 360})

    def test_every_gold_passage_has_a_company_and_year(self):
        _, gold, _ = S.load_population("retrieval")
        self.assertFalse([p for ids in gold.values() for p in ids if not S.filing(p) or S.filing(p)[0] not in S.SECTOR])


if __name__ == "__main__":
    unittest.main()
