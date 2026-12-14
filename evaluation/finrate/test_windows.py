"""Offline SUPPLEMENTARY Fin-RATE tests on synthetic data."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.generation.context import build_context
from engine.generation.run import run
from engine.hybrid import finrate_windows as w
from engine.hybrid.arms import hybrid_retrieve, stock_retrieve, HYBRID, HYBRID_NO_WALK
from engine.hybrid.runtime import Corpus
from engine.hybrid.vector_arms import make_vector_retriever

TEXT = "α short\n" * 4000 + "inventory turnover rose. " * 25
ROW = dict(dataset="finrate", company="VLO", filing_type="10-K", fiscal_year=None,
           passage_id="doc_1", text=TEXT)
ROWS = {"doc_1": ROW}
QUESTION = "What happened to inventory?"


class WindowTests(unittest.TestCase):
    def test_overlap_and_ties(self):
        spans = list(w.offsets(TEXT))
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(TEXT))
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertEqual(end - start, 240)
        self.assertEqual(w.best(TEXT, ["absent"]), spans[0])
        self.assertEqual(w.best(TEXT, ["inventory"]), spans[-1])
        self.assertEqual(list(w.offsets("x" * 2001)), [(0, 2000), (1760, 2001)])
        repeated = "inventory " + "a " * 995 + "inventory " * 200
        self.assertGreater(w.best(repeated, ["inventory"])[0], 0)

    def test_render_and_validation(self):
        result = w.select(QUESTION, ["doc_1", "doc_1"], ROWS, 10, 6000)
        self.assertEqual(result["passage_ids"], ["doc_1"])
        passages = w.resolve(result, ROWS, 6000)
        self.assertIn("inventory", passages[0]["text"])
        prompt, shown = build_context(QUESTION, passages, result["tokens"])
        self.assertIn(result["passages"][0], prompt)
        self.assertEqual(list(shown.values()), ["doc_1"])
        self.assertEqual(w.select(QUESTION, ["doc_1"], ROWS, 1, result["tokens"] - 1)["window_ids"], [])
        for changes in [dict(window_ids=["doc_1@0:2"]), dict(window_ids=[]), dict(tokens=42),
                        dict(window_version="stale"), dict(window_ids=["other@0:2000"])]:
            with self.assertRaises(ValueError):
                w.resolve(dict(result, **changes), ROWS, 6000)

    def test_five_arms(self):
        corpus = Corpus(ROWS)
        search = lambda *args: [("doc_1", 1)]
        graph = SimpleNamespace(retrieve=AsyncMock(return_value=SimpleNamespace(
            context_records=[SimpleNamespace(kind="passage", id=next(iter(corpus.piece_of_version)))],
            subgraph=SimpleNamespace(entities=[], relations=[]))))
        args = (QUESTION, "finrate", 10, 6000)
        results = [asyncio.run(stock_retrieve(*args, graph=graph, corpus=corpus, window_version=w.VERSION))]
        with patch("engine.hybrid.arms.graph_candidates", new=AsyncMock(return_value=[])), \
             patch("engine.hybrid.arms.find_entry_nodes"):
            for config in [HYBRID, HYBRID_NO_WALK]:
                results.append(asyncio.run(hybrid_retrieve(*args, graph=graph, catalog=None, corpus=corpus,
                                                           vector=search, config=config, window_version=w.VERSION)))
        with patch("engine.hybrid.vector_arms.runtime") as rt:
            rt.return_value.corpus.return_value = corpus
            for name in ["vector", "vector_filtered"]:
                fn = make_vector_retriever(name, search=search, window_version=w.VERSION)
                results.append(fn(*args))
                with self.assertRaises(ValueError):
                    fn(QUESTION, "finmultihopqa", 10, 6000)
                plain = make_vector_retriever(name, search=search)(*args)
                self.assertNotIn("window_ids", plain)
                self.assertEqual(plain["passage_ids"], [])
        for r in results:
            self.assertEqual(r["window_ids"], results[0]["window_ids"])
            self.assertIn("inventory", r["passages"][0])

    def test_cache_and_citations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data, frozen = root / "data/finrate", root / "datasets/finrate/frozen"
            data.mkdir(parents=True)
            frozen.mkdir(parents=True)
            (data / "corpus.jsonl").write_text(json.dumps(ROW))
            (data / "questions.jsonl").write_text(json.dumps(dict(question_id="q", question=QUESTION)))
            (frozen / "dev_ids.json").write_text('["q"]')

            def retrieve(question, dataset, top_k, token_budget):
                return dict(w.select(question, ROWS, ROWS, top_k, token_budget), graph_paths=[])

            retrieve.window_version = w.VERSION
            options = dict(root=root, dataset="finrate", arm="standin", split="dev", retrieve=retrieve)
            self.assertTrue(run(**options)["complete"])
            answers = root / "results/finrate" / w.VERSION / "dev/standin/answers.jsonl"
            record = json.loads(answers.read_bytes())
            self.assertEqual(record["citations"], ["doc_1"])
            self.assertEqual(record["window_ids"], record["citation_window_ids"])
            self.assertTrue((root / ".cache" / w.VERSION).is_dir())
            self.assertFalse((root / ".cache/retrieval").exists())
            self.assertFalse((root / "results/finrate/standin").exists())
            with self.assertRaises(ValueError):
                run(**dict(options, dataset="finmultihopqa"))
