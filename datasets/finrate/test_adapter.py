"""SUPPLEMENTARY Fin-RATE adapter checks, offline."""
import json
import unittest
from collections import Counter

import adapter as a


class AdapterTests(unittest.TestCase):
    def test_company_first(self):
        text = "FY2024 (USD millions)\n| Item | FY2024 |\n|---|---|\n| Revenue | 5 |\n\u2028"
        rows = [{"_id": pid, "title": f"{ticker}_2025-02-26_10-K_00_item_1", "text": text}
                for pid, ticker in [("a", "VLO"), ("b", "VLO"), ("c", "PSX"), ("d", "GS")]]
        corpus, source = a.passages(rows)
        self.assertEqual(set(corpus), {"a", "b", "c"})
        self.assertEqual(corpus["a"], dict(dataset="finrate", passage_id="a", company="VLO",
                                           section=rows[0]["title"], text=text, filing_date="2025-02-26",
                                           fiscal_year=None, filing_type="10-K", source_url=None))
        tasks = {"EC-QA": [dict(q_id="ec", question="Compare", doc_ids=["a", "c"], answer="hidden"),
                           dict(q_id="outside", question="Compare", doc_ids=["a", "d"])],
                 "DR-QA": [dict(q_id="dr", question="When?", doc_id="c", key_points=["hidden"])]}
        questions, gold, labels = a.covered(tasks, corpus, source)
        self.assertEqual(gold, {"ec": ["a", "c"], "dr": ["c"]})
        self.assertEqual(labels, {"ec": "EC-QA", "dr": "DR-QA"})
        self.assertTrue(all(set(row) == {"question_id", "question"} for row in questions.values()))
        self.assertIn("b", corpus)
        with self.assertRaises(ValueError):
            a.passages(rows + rows)
        with self.assertRaises(ValueError):
            a.covered(tasks, corpus, {"a", "b", "c"})

    def test_frozen(self):
        manifest = json.loads((a.FROZEN / "manifest.json").read_bytes())
        for name, expected in manifest["frozen_sha256"].items():
            self.assertEqual(a.digest((a.FROZEN / name).read_bytes()), expected)
        labels = json.loads((a.FROZEN / "tasks.json").read_bytes())
        self.assertEqual(Counter(labels.values()), a.COUNTS)
        ids = a.splits(dict(reversed(list(labels.items()))))
        for split, values in ids.items():
            self.assertEqual(values, json.loads((a.FROZEN / f"{split}_ids.json").read_bytes()))
        self.assertFalse(set(ids["dev"]) & set(ids["retrieval"]))
        self.assertEqual(set(ids["dev"]) | set(ids["retrieval"]), set(labels))
        self.assertEqual([len(ids[k]) for k in ("dev", "retrieval", "test")], [39, 747, 244])
        self.assertEqual(manifest["input_sha256"], a.SHA)
