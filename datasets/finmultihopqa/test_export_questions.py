"""Tests for export_questions.py on a made-up benchmark file.
Run: uv run python -m unittest discover -s datasets/finmultihopqa
"""
import hashlib, json, shutil, sys, tempfile, unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_questions as E

SECRET = "SECRET_REFERENCE"
ROWS = [
    {"id": "qualitative_2hop_intra_doc-00001", "question": "What does GM say about ventures?"},
    {"id": "quantitative_2hop_cross_year-00002", "question": "How did Disney's segments change — and why?"},
    {"id": "qualitative_2hop_cross_company-00003", "question": "What links CVX and XOM?"},
    {"id": "qualitative_2hop_cross_company-00004", "question": "A question outside the slice."},
]


class Export(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.source, self.frozen, self.out = self.tmp / "test.parquet", self.tmp / "frozen", self.tmp / "out" / "questions.jsonl"
        pq.write_table(pa.table({
            "id": [r["id"] for r in ROWS], "question": [r["question"] for r in ROWS],
            "answer": [f"{SECRET} answer {i}" for i in range(len(ROWS))],
            "reasoning_steps": [[f"{SECRET} step"] for _ in ROWS], "pattern": [f"{SECRET} pattern" for _ in ROWS],
            "hops": [[{"relationship": f"{SECRET} relation", "source_file": "GM_10k_2023.pdf", "page_id": "page_1",
                       "chunk_id": "chunk_1", "chunk_text": f"{SECRET} evidence"}] for _ in ROWS]}), self.source)
        self.frozen.mkdir()
        self.write("dev_ids.json", [ROWS[0]["id"]])
        self.write("retrieval_ids.json", [ROWS[1]["id"], ROWS[2]["id"]])
        self.write("gold_passages.json", {ROWS[0]["id"]: [f"{SECRET}|page_1|chunk_1"]})
        self.write("manifest.json", {"source_sha256": hashlib.sha256(self.source.read_bytes()).hexdigest()})

    def write(self, name, content):
        (self.frozen / name).write_text(json.dumps(content))

    def test_writes_id_and_question_only_for_the_frozen_slice(self):
        self.assertEqual(E.export(self.source, self.frozen, self.out), 3)
        records = [json.loads(line) for line in self.out.read_text().splitlines()]
        self.assertEqual(records, sorted(({"question_id": r["id"], "question": r["question"]} for r in ROWS[:3]),
                                         key=lambda r: r["question_id"]))
        self.assertTrue(all(list(r) == ["question_id", "question"] for r in records))

    def test_nothing_but_question_text_leaves_the_benchmark_file(self):
        E.export(self.source, self.frozen, self.out)
        self.assertNotIn(SECRET, self.out.read_text())
        self.assertNotIn("outside the slice", self.out.read_text())

    def test_frozen_files_are_left_alone(self):
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.frozen.iterdir()}
        E.export(self.source, self.frozen, self.out)
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.frozen.iterdir()}, before)

    def test_does_not_need_the_gold_passages(self):
        (self.frozen / "gold_passages.json").unlink()
        self.assertEqual(E.export(self.source, self.frozen, self.out), 3)

    def test_refuses_another_source_file(self):
        self.write("manifest.json", {"source_sha256": "0" * 64})
        with self.assertRaisesRegex(SystemExit, "not the file the slice was frozen from"):
            E.export(self.source, self.frozen, self.out)
        self.assertFalse(self.out.exists())

    def test_refuses_when_a_frozen_question_has_no_text(self):
        self.write("retrieval_ids.json", [ROWS[1]["id"], "qualitative_2hop_intra_doc-99999"])
        with self.assertRaisesRegex(SystemExit, "1 frozen questions have no text"):
            E.export(self.source, self.frozen, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
