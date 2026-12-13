"""Tests for check_corpus.py on a made-up slice in a temporary tree.
Run: uv run python -m unittest discover -s datasets/finmultihopqa

The script finds its files relative to itself, so each test copies it into a tree that holds a tiny
frozen slice: one group of 25 questions (5 tuning, 20 reported), two passages and their manifest.
"""
import hashlib, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ODD = "  line separator,   paragraph separator, \x85 next line, \x0c form feed"   # str.splitlines() breaks on all four
QUESTIONS = [f"qualitative_2hop_intra_doc-{n:05d}" for n in range(1, 26)]
DEV, REPORTED = QUESTIONS[:5], QUESTIONS[5:]


def passage(passage_id, year, text):
    return {"passage_id": passage_id, "dataset": "finmultihopqa", "company": "GM", "fiscal_year": year, "filing_type": "10-K",
            "filing_date": None, "section": None, "text": text, "source_url": None}


class CheckCorpus(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.here = self.root / "datasets" / "finmultihopqa"
        self.frozen, self.data = self.here / "frozen", self.root / "data" / "finmultihopqa"
        self.frozen.mkdir(parents=True)
        self.data.mkdir(parents=True)
        shutil.copy(HERE / "check_corpus.py", self.here)
        self.passages = [passage("GM_10k_2023.pdf|page_1|chunk_1", 2023, "GM joint ventures in 2023."),
                         passage("GM_10k_2024.pdf|page_1|chunk_1", 2024, "GM joint ventures in 2024.")]
        self.questions = [{"question_id": q, "question": f"What about ventures, number {i}?"} for i, q in enumerate(QUESTIONS)]

    def write_slice(self):
        """Write the corpus and questions the way the freeze and the export do (ensure_ascii=False), then the frozen files."""
        raw = lambda records: "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        (self.data / "corpus.jsonl").write_text(raw(self.passages))
        (self.data / "questions.jsonl").write_text(raw(self.questions))
        dump = lambda name, obj: (self.frozen / name).write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
        dump("companies.json", ["GM"])
        dump("dev_ids.json", DEV)
        dump("retrieval_ids.json", REPORTED)
        dump("test_ids.json", REPORTED)
        dump("gold_passages.json", {q: [p["passage_id"] for p in self.passages] for q in QUESTIONS})
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        dump("manifest.json", {"companies": ["GM"], "closed_questions": 25, "dev": 5, "test": 20, "retrieval": 20, "groups": 1,
                               "min_closed_per_group": 25, "passages": 2, "filings": 2,
                               "corpus_chars": sum(len(p["text"]) for p in self.passages),
                               "corpus_sha256": sha(self.data / "corpus.jsonl"), "test_ids_sha256": sha(self.frozen / "test_ids.json")})

    def check(self):
        return subprocess.run([sys.executable, str(self.here / "check_corpus.py")], capture_output=True, text=True)

    def test_a_plain_slice_passes(self):
        self.write_slice()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All checks passed", result.stdout)
        self.assertNotIn("FAIL", result.stdout)

    def test_line_break_characters_inside_a_text_do_not_split_a_record(self):
        self.passages[0]["text"] += " " + ODD
        self.questions[3]["question"] += " " + ODD
        self.write_slice()
        for name in ("corpus.jsonl", "questions.jsonl"):
            text = (self.data / name).read_text()
            self.assertGreater(len(text.splitlines()), text.count("\n"))   # splitlines() would cut a record in two
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("All checks passed", result.stdout)

    def test_it_still_fails_on_a_changed_corpus(self):
        self.write_slice()
        self.passages[1]["text"] += " changed after the freeze"
        (self.data / "corpus.jsonl").write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in self.passages))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL  corpus sha256", result.stdout)

    def test_it_still_fails_on_an_extra_field_in_the_questions(self):
        self.questions[0]["answer"] = "leaked"
        self.write_slice()
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL  every line holds question_id and question, and nothing else", result.stdout)


if __name__ == "__main__":
    unittest.main()
