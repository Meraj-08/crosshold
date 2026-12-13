"""Tests for label_audit.py: the twin rule, the question tags and, when the data is on disk, the counts.
Run: uv run python -m unittest discover -s evaluation/finmultihopqa
"""
import contextlib, io, json, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import label_audit as A
import score as S

HAVE_DATA = (A.DATA / "corpus.jsonl").is_file() and (A.DATA / "questions.jsonl").is_file()
LONG = "The Company's reportable segments are Entertainment, Sports and Experiences, and revenue is reported for each. "


def corpus_of(*passages):
    return {pid: {"passage_id": pid, "text": text} for pid, text in passages}


class TwinRule(unittest.TestCase):
    def test_content_is_compared_on_letters_and_digits(self):
        self.assertEqual(A.twin_kind(LONG, LONG), "identical")
        self.assertEqual(A.twin_kind("| Pension plans | $ 291 | $ 316 | health & welfare plans |", "|pension plans|$291|$316|Health &welfare plans|"), "identical")
        self.assertEqual(A.twin_kind("## Table of Contents\n" + LONG * 4, LONG * 4), "near")
        self.assertIsNone(A.twin_kind(LONG, "Southern Company's regulated utilities serve customers in three states and nothing here matches at all."))

    def test_near_empty_passages_are_never_twins(self):
        for a, b in (("\n", "\n"), ("", ""), (" \n ", "\n"), ("Table of Contents", "Table of Contents"), ("| | |", "| | |"), ("See Note 12.", "See Note 12.")):
            self.assertIsNone(A.twin_kind(a, b), (a, b))
        self.assertEqual(A.build_twins(corpus_of(("DIS_10k_2023.pdf|page_9|chunk_3", "\n"), ("DIS_10k_2024.pdf|page_9|chunk_3", "\n"),
                                                 ("DIS_10k_2023.pdf|page_2|chunk_1", "Table of Contents"), ("DIS_10k_2024.pdf|page_2|chunk_1", "Table of Contents"))), [])
        self.assertEqual(A.twin_kind("x" * 24, "x" * 24), None)
        self.assertEqual(A.twin_kind("x" * 25, "x" * 25), "identical")

    def test_only_the_two_files_of_one_filing_are_paired(self):
        """A paragraph a company repeats in every year's 10-K is the same words in different filings: not twins."""
        boilerplate = corpus_of(("COP_10k_2023.pdf|page_5|chunk_1", LONG), ("COP_10k_2024.pdf|page_5|chunk_1", LONG),
                                ("DIS_10k_2022.pdf|page_5|chunk_1", LONG), ("DIS_10k_2023.pdf|page_5|chunk_1", LONG),
                                ("GM_10k_2022.pdf|page_5|chunk_1", LONG), ("GM_10k_2022.pdf|page_6|chunk_1", LONG))
        self.assertEqual(A.build_twins(boilerplate), [])
        boilerplate["DIS_10k_2024.pdf|page_5|chunk_1"] = {"passage_id": "DIS_10k_2024.pdf|page_5|chunk_1", "text": LONG}
        self.assertEqual(A.build_twins(boilerplate), [("DIS_10k_2023.pdf|page_5|chunk_1", "DIS_10k_2024.pdf|page_5|chunk_1", "identical")])

    def test_the_position_and_the_content_must_both_match(self):
        other = "Net periodic benefit cost for the pension plans and the postretirement medical plans is shown in the table below."
        corpus = corpus_of(("DIS_10k_2023.pdf|page_1|chunk_1", LONG), ("DIS_10k_2024.pdf|page_1|chunk_2", LONG),     # same content, other position
                           ("DIS_10k_2023.pdf|page_2|chunk_1", LONG), ("DIS_10k_2024.pdf|page_2|chunk_1", other),    # same position, other content
                           ("DIS_10k_2023.pdf|page_3|chunk_1", LONG), ("DIS_10k_2024.pdf|page_3|chunk_1", LONG.lower().replace(" ", "  ")))
        self.assertEqual(A.build_twins(corpus), [("DIS_10k_2023.pdf|page_3|chunk_1", "DIS_10k_2024.pdf|page_3|chunk_1", "identical")])

    def test_the_scorer_accepts_what_the_rule_builds(self):
        corpus = corpus_of(("DIS_10k_2023.pdf|page_3|chunk_1", LONG), ("DIS_10k_2024.pdf|page_3|chunk_1", LONG))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "twins.json"
            path.write_text(json.dumps({"pairs": [[a, b] for a, b, _ in A.build_twins(corpus)]}))
            self.assertEqual(len(S.load_twins(path)), 2)


class Tags(unittest.TestCase):
    def test_tags(self):
        gold = {"q1": ["GM_10k_2022.pdf|page_1|chunk_1"], "q2": ["GM_10k_2022.pdf|page_1|chunk_1", "GM_10k_2023.pdf|page_1|chunk_1"],
                "q3": ["GM_10k_2023.pdf|page_1|chunk_1"], "q4": ["DIS_10k_2023.pdf|page_1|chunk_1"], "q5": ["DIS_10k_2023.pdf|page_1|chunk_1"],
                "q6": ["DIS_10k_2024.pdf|page_1|chunk_1"], "q7": ["GM_10k_2022.pdf|page_1|chunk_1"], "q8": ["DIS_10k_2022.pdf|page_1|chunk_1"]}
        text = {"q1": "What was GM's revenue in 2022?", "q2": "How did it change from 2021 to 2022?", "q3": "What was it in 2022?",
                "q4": "What were Disney's segments in fiscal 2023?", "q5": "How did they change from 2023 to 2024?",
                "q6": "What were they in 2023?", "q7": "What does GM say about ventures?", "q8": "What was Disney's revenue in 2022?"}
        self.assertEqual(A.build_tags(sorted(gold), gold, text),
                         {"q1": ["asks_2022_evidence_fiscal_2021"], "q4": ["asks_2023_evidence_disney_fiscal_2024"]})


@unittest.skipUnless(HAVE_DATA, "needs data/finmultihopqa/corpus.jsonl and questions.jsonl (make freeze, make questions)")
class RealSlice(unittest.TestCase):
    """The counts reported from this audit, and the two files derived from it."""

    @classmethod
    def setUpClass(cls):
        cls.corpus, cls.gold, cls.ids, cls.text = A.load()
        cls.counts = A.audit(cls.corpus, cls.gold, cls.ids, cls.text)

    def split(self, section, name):
        return [self.counts[section][name][s] for s in A.SPLITS]

    def test_the_disney_filing_held_twice(self):
        self.assertEqual(self.counts["disney"], {
            "passages_in_first": 45, "passages_in_second": 56, "same_position_in_both": 25, "twin_pairs": 25, "identical_pairs": 20,
            "near_pairs": 5, "byte_identical_pairs": 2, "october_1_2022_mentions": 9, "of_which_exhibit_cross_references": 7,
            "of_which_opening_balances": 2, "september_28_2024_mentions": 8})

    def test_counts_a(self):
        self.assertEqual(self.split("a", "gold_in_either_disney_file"), [4, 14, 133, 137])
        self.assertEqual(self.split("a", "gold_in_both"), [1, 7, 41, 42])
        self.assertEqual(self.split("a", "a_gold_passage_has_a_twin"), [4, 12, 108, 112])
        self.assertEqual(self.split("a", "twin_identical"), [4, 11, 92, 96])
        self.assertEqual(self.split("a", "twin_near_only"), [0, 1, 16, 16])
        self.assertEqual(self.split("a", "twin_not_gold"), [3, 9, 86, 89])
        self.assertEqual(self.split("a", "both_twins_gold"), [1, 3, 25, 26])
        self.assertEqual(self.split("a", "max_recall_change_points"), [1.85, 1.39, 2.49, 2.46])
        self.assertEqual(self.split("a", "max_chain_change_points"), [3.33, 2.5, 4.41, 4.37])

    def test_counts_b(self):
        self.assertEqual(self.split("b", "names_2022_gold_in_shifted_file"), [22, 83, 540, 562])
        self.assertEqual(self.split("b", "and_not_2021"), [22, 81, 526, 548])
        self.assertEqual(self.split("b", "names_2023_gold_in_first_disney_file"), [0, 4, 46, 46])
        self.assertEqual(self.split("b", "and_not_2024"), [0, 1, 21, 21])
        self.assertEqual(self.split("b", "gold_in_a_mislabelled_file"), [39, 169, 947, 986])
        self.assertEqual(self.split("b", "or_in_the_twin_side"), [40, 174, 1007, 1047])
        self.assertEqual(self.counts["b"]["label_status"]["retrieval"], {"correct": 941, "disney_2023_2024": 133, "seven_2022": 874})

    def test_the_355_and_its_causes(self):
        self.assertEqual(self.counts["year_mismatch"]["retrieval"], {
            "name_a_year": 1464, "label_mismatch": 355, "by_cause": {"disney_2023": 21, "other": 153, "seven_2022": 181},
            "gone_with_true_year": 173, "new_with_true_year": 449, "mismatch_with_true_year": 631})

    def test_counts_c(self):
        reported = self.counts["c"]["retrieval"]
        self.assertEqual({k: (v["one_side"], v["all_sides"], v["total"]) for k, v in reported.items()}, {
            "cross_company qualitative 2-hop": (0, 23, 69), "cross_company qualitative 3-hop": (0, 46, 125),
            "cross_company quantitative 2-hop": (0, 39, 104), "cross_company quantitative 3-hop": (0, 62, 204),
            "cross_year qualitative 2-hop": (70, 0, 104), "cross_year qualitative 3-hop": (211, 0, 289),
            "cross_year quantitative 2-hop": (54, 0, 115), "cross_year quantitative 3-hop": (246, 0, 318)})
        self.assertEqual(self.split("c_cases", "cross_year_spanning_a_shifted_2022_and_a_2023_file"), [17, 56, 311, 328])
        self.assertEqual(self.split("c_cases", "cross_year_spanning_both_disney_files"), [1, 7, 41, 42])
        self.assertEqual(self.split("c_cases", "and_gold_only_in_those_two"), [0, 2, 22, 22])
        self.assertEqual(self.split("c_cases", "cross_company_with_first_disney_file"), [0, 0, 0, 0])
        self.assertEqual(self.split("c_cases", "intra_doc_in_a_mislabelled_file"), [10, 39, 196, 206])
        self.assertEqual((self.counts["c_cases"]["cross_year_with_a_side_mislabelled"]["overall"], self.counts["c_cases"]["cross_year"]["overall"]), (603, 856))

    def test_repeated_text_elsewhere_is_not_twinned(self):
        self.assertEqual(self.counts["identical_text_groups"], {"disney_same_filing": 20, "near_empty": 1, "same_company_other_years": 26, "same_file": 2})
        self.assertEqual(self.counts["near_empty_passages_sharing_a_text"], 27)
        stands_for = S.load_twins()
        groups = {}
        for pid, p in self.corpus.items():
            groups.setdefault(A.squash(p["text"]), []).append(pid)
        for text, members in groups.items():
            files = {A.file_of(m) for m in members}
            if len(members) > 1 and files != set(S.SAME_FILING):        # near-empty passages and repeated paragraphs
                self.assertFalse([m for m in members if m in stands_for and len(text) < A.MIN_TWIN_CHARS])
                self.assertEqual(len({stands_for.get(m, m) for m in members}), len(members))   # no two of them stand for each other
        for pid in stands_for:
            self.assertGreaterEqual(len(A.squash(self.corpus[pid]["text"])), A.MIN_TWIN_CHARS)

    def test_the_committed_files_are_what_the_data_gives(self):
        self.assertEqual(json.loads(S.TWINS.read_text()), A.twins_file(self.corpus, A.DATA / "corpus.jsonl"))
        tags = A.tags_file(self.ids, self.gold, self.text, A.DATA / "questions.jsonl", S.FROZEN)
        self.assertEqual(json.loads(A.TAGS.read_text()), tags)
        per_tag = lambda split: [sum(1 for q in self.ids[split] if tag in tags["questions"].get(q, [])) for tag in A.TAG_NAMES]
        self.assertEqual((per_tag("dev"), per_tag("test"), per_tag("retrieval"), per_tag("overall")), ([22, 0], [81, 1], [526, 21], [548, 21]))

    def test_the_tags_file_names_questions_and_tags_only(self):
        text = A.TAGS.read_text()
        self.assertNotIn("|page_", text)                                  # no passage id
        self.assertEqual(set(json.loads(text)), {"about", "tags", "questions_sha256", "gold_sha256", "questions"})

    def test_command_checks_and_rebuilds(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(S.TWINS, tmp / "twins.json")
        shutil.copy(A.TAGS, tmp / "question_tags.json")
        def call(*args):
            out = io.StringIO()
            with mock.patch.object(A, "TWINS", tmp / "twins.json"), mock.patch.object(A, "TAGS", tmp / "question_tags.json"), \
                    mock.patch.object(Path, "relative_to", lambda self, other: self), contextlib.redirect_stdout(out):
                return A.main(list(args)), out.getvalue()
        code, printed = call()
        self.assertEqual(code, 0)
        self.assertIn("twins.json and question_tags.json match the data on disk", printed)
        self.assertNotIn("|page_", printed)                               # counts only
        self.assertNotRegex(printed, r"(qualitative|quantitative)_\dhop")
        stale = json.loads((tmp / "twins.json").read_text())
        stale["pairs"].pop()
        (tmp / "twins.json").write_text(json.dumps(stale))
        code, printed = call()
        self.assertEqual(code, 1)
        self.assertIn("OUT OF DATE", printed)
        self.assertEqual(call("--write")[0], 0)
        self.assertEqual(json.loads((tmp / "twins.json").read_text()), json.loads(S.TWINS.read_text()))


if __name__ == "__main__":
    unittest.main()
