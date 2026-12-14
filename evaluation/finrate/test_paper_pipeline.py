"""SUPPLEMENTARY Fin-RATE paper comparison: metric definitions, verdict parsing and BM25, on synthetic inputs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evaluation.finrate import paper_baselines as b
from evaluation.finrate import paper_pipeline as p


class PaperComparisonTests(unittest.TestCase):
    def test_retrieval_metrics_follow_the_paper(self):
        m = p.retrieval_metrics(["n1", "g1", "n2", "n3", "n4", "g2"], {"g1", "g2", "g3"})
        self.assertEqual((m["R@1"], m["R@5"], m["R@10"]), (0.0, 1.0, 1.0))  # any gold chunk in the top K
        self.assertEqual((m["P@1"], m["P@5"], m["P@10"]), (0.0, 0.2, 0.2))
        self.assertEqual(m["MRR"], 0.5)
        self.assertAlmostEqual(m["gold_recall@10"], 2 / 3)
        self.assertEqual(m["chain@10"], 0.0)
        self.assertEqual(p.retrieval_metrics([], {"g"})["MRR"], 0.0)

    def test_verdict_uses_the_papers_pattern(self):
        self.assertEqual(p.verdict("ANALYSIS: ok\nKEY POINTS:\n1. [PRESENT]\nVERDICT: partial"), "PARTIAL")
        self.assertEqual(p.verdict("VERDICT: [CORRECT|INCORRECT]"), None)  # an unfilled template is not a verdict
        self.assertIsNone(p.verdict("no verdict here"))

    def test_judge_prompt_is_the_pinned_template(self):
        prompt = p.judge_prompt("Q?", "gold {x}", "generated", ["first", "second"])
        self.assertIn("QUESTION:\nQ?\n\nGOLD ANSWER:\ngold {x}\n\nGENERATED ANSWER:\ngenerated", prompt)
        self.assertIn("KEY POINTS TO CHECK:\n1. first\n2. second\n", prompt)
        self.assertIn("(none)", p.judge_prompt("Q?", "g", "a", []))

    def test_bm25_prefers_the_matching_document(self):
        index = b.BM25(["refinery throughput rose", "apparel sales fell", "the the the"])
        scores = index.scores("Refinery throughput")
        self.assertEqual(max(range(3), key=scores.__getitem__), 0)
        self.assertEqual(scores[2], 0.0)

    def test_minmax_and_top_are_deterministic(self):
        self.assertEqual(b.top([1.0, 3.0, 3.0], ["c", "b", "a"], 2), [("a", 3.0), ("b", 3.0)])
        self.assertEqual(b.minmax([("a", 3.0), ("b", 1.0)]), {"a": 1.0, "b": 0.0})
        self.assertEqual(b.minmax([("a", 2.0)]), {"a": 1.0})


if __name__ == "__main__":
    unittest.main()
