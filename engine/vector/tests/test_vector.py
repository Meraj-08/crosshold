"""engine/vector and engine/reranker, offline: a hashed bag-of-words embedder and a lexical reranker stand in
for the ONNX models, so these tests download nothing and check the logic, not retrieval quality."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import engine.vector as V
from engine.graph.entry import content_tokens
from engine.hybrid.vector_arms import make_vector_retriever
from engine.vector import index as X

DS = "toyset"
DIM = 64


def fake_embed(self, texts, batch_size=32):
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, text in enumerate(texts):
        for tok in content_tokens(text.replace(X.QUERY_PREFIX, "")):
            out[i, int(hashlib.md5(tok.encode()).hexdigest(), 16) % DIM] += 1.0
    norms = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.maximum(norms, 1e-12)


def fake_count(self, texts):
    """Whitespace tokens plus the two special tokens: a stand-in for the model's tokenizer, which needs a download."""
    return [len(t.split()) + 2 for t in texts]


def fake_rerank(query, texts, model=None):
    q = set(content_tokens(query))
    return [float(len(q & set(content_tokens(t)))) for t in texts]


def row(pid, company, year, text):
    return {"passage_id": pid, "dataset": DS, "company": company, "fiscal_year": year, "filing_type": "10-K",
            "filing_date": None, "section": None, "text": text, "source_url": None}


ROWS = [
    row("XOM_2023_a", "XOM", 2023, "ExxonMobil Qatar LNG capacity grew with new trains in the North Field."),
    row("XOM_2024_a", "XOM", 2024, "ExxonMobil Guyana production rose; Qatar LNG volumes were stable."),
    row("CVX_2023_a", "CVX", 2023, "Chevron holds a 36.4 percent interest in Angola LNG Limited."),
    row("CVX_2024_a", "CVX", 2024, "Chevron Tengiz expansion in Kazakhstan reached first oil."),
    row("DUK_2023_a", "DUK", 2023, "Duke Energy owns a 7.5 percent stake in Sabal Trail Transmission pipeline."),
    row("NEE_2023_a", "NEE", 2023, "A NextEra Energy Resources subsidiary holds 42.5 percent of Sabal Trail Transmission."),
    row("DIS_2022_a", "DIS", 2022, "Disney reorganized its segments into Disney Media and Entertainment Distribution and Parks. " * 60),
]


class VectorCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "data" / DS).mkdir(parents=True)
        self.corpus = self.tmp / "data" / DS / "corpus.jsonl"
        self.corpus.write_text("".join(json.dumps(r) + "\n" for r in ROWS))
        for patcher in (mock.patch.dict(os.environ, {"CROSSHOLD_ROOT": str(self.tmp)}),
                        mock.patch.object(X.Embedder, "embed", fake_embed),
                        mock.patch.object(X.Embedder, "count_tokens", fake_count),
                        mock.patch.object(V, "rerank", fake_rerank)):
            patcher.start()
            self.addCleanup(patcher.stop)
        X._loaded.clear()
        self.addCleanup(X._loaded.clear)
        self.meta = X.build(DS, log=lambda m: None)


class Chunks(VectorCase):
    def test_chunks_are_header_plus_exact_slices(self):
        chunks = X.chunk_corpus(ROWS)
        disney = [c for c in chunks if c.passage_id == "DIS_2022_a"]
        self.assertGreater(len(disney), 1)
        self.assertEqual([c.n for c in disney], list(range(len(disney))))
        for c in chunks:
            head, body = c.text.split("\n", 1)
            self.assertTrue(head.startswith(f"[Company: {c.company} | Fiscal year: FY{c.fiscal_year}"))
            self.assertIn(body, next(r["text"] for r in ROWS if r["passage_id"] == c.passage_id))

    def test_meta_records_corpus_and_model(self):
        self.assertEqual(self.meta["corpus_sha256"], X.sha256(self.corpus))
        self.assertEqual((self.meta["passages"], self.meta["cost_usd"]), (len(ROWS), 0.0))
        self.assertEqual((self.meta["version"], self.meta["max_chunk_tokens"]), (2, X.MAX_CHUNK_TOKENS))
        self.assertEqual(self.meta["longest_chunk_tokens"], max(fake_count(None, [c.text for c in X.load(DS).chunks])))

    def test_number_heavy_chunks_are_cut_to_the_token_limit(self):
        table = "\n".join("| " + " | ".join(f"{(r * 7 + c) % 97}.{c}" for c in range(12)) + " |" for r in range(300))
        rows = [row("TBL_2023_a", "XOM", 2023, "Segment results follow.\n\n" + table + "\n\nAll figures in millions.")]
        count = lambda texts: fake_count(None, texts)  # noqa: E731
        self.assertGreater(max(count([c.text for c in X.chunk_corpus(rows)])), 200)   # by characters alone: too long
        chunks = X.chunk_corpus(rows, count_tokens=count, max_tokens=200)
        self.assertLessEqual(max(count([c.text for c in chunks])), 200)
        self.assertEqual([c.n for c in chunks], list(range(len(chunks))))
        text, at = rows[0]["text"], 0
        for c in chunks:                                     # exact slices, in order, covering the passage
            body = c.text.split("\n", 1)[1]
            found = text.index(body, at)
            self.assertFalse(text[at:found].strip())
            at = found + len(body)
        self.assertFalse(text[at:].strip())

    def test_build_bounds_chunks_by_the_models_window(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other)
        (other / "data" / DS).mkdir(parents=True)
        table = "\n".join(" ".join(str((r + c) % 10) for c in range(40)) for r in range(60))   # about 800 tokens per 1,600 characters
        rows = [row("TBL_2023_a", "XOM", 2023, table)]
        (other / "data" / DS / "corpus.jsonl").write_text(json.dumps(rows[0]) + "\n")
        self.assertGreater(max(fake_count(None, [c.text for c in X.chunk_corpus(rows)])), 512)
        meta = X.build(DS, log=lambda m: None, root=other)
        self.assertEqual(meta["max_chunk_tokens"], 512)
        self.assertLessEqual(meta["longest_chunk_tokens"], 512)
        self.assertGreater(meta["longest_chunk_tokens"], 256)


class Search(VectorCase):
    def test_returns_passage_ids_best_first_without_duplicates(self):
        out = V.search("Qatar LNG capacity ExxonMobil", DS, 5)
        ids = [p for p, _ in out]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all("#" not in p for p in ids))
        self.assertEqual(ids[0], "XOM_2023_a")
        self.assertEqual([s for _, s in out], sorted((s for _, s in out), reverse=True))

    def test_k_caps_the_list(self):
        self.assertEqual(len(V.search("energy", DS, 3)), 3)


class TrueTopK(unittest.TestCase):
    """6 passages x 10 chunks; the two first passages' chunks hold the 20 best chunk scores. Cutting the chunk list
    before collapsing to passages would return only those two; k=4 must give 4 passages by best chunk."""

    def setUp(self):
        from types import SimpleNamespace
        best = {"P0": 0.99, "P1": 0.98, "P2": 0.50, "P3": 0.40, "P4": 0.60, "P5": 0.30}
        chunks, dense = [], []
        for pid, top in best.items():
            for n in range(10):
                chunks.append(SimpleNamespace(passage_id=pid))
                dense.append(top - (0 if n == 0 else 0.0001 * n + (0.4 if pid in ("P0", "P1") and n else 0.25)))
        dense = np.array(dense)
        dense[[i for i, c in enumerate(chunks) if c.passage_id in ("P0", "P1")]] = np.linspace(0.99, 0.9, 20)
        self.index = SimpleNamespace(chunks=chunks, dense_scores=lambda q: dense)

    def test_k_unique_passages_in_best_chunk_order(self):
        with mock.patch.object(V, "load", return_value=self.index):
            out = V.search("anything", "toy", 4)
        self.assertEqual([p for p, _ in out], ["P0", "P1", "P4", "P2"])
        self.assertEqual([s for _, s in out], sorted((s for _, s in out), reverse=True))

    def test_ties_break_by_chunk_index(self):
        from types import SimpleNamespace
        index = SimpleNamespace(chunks=[SimpleNamespace(passage_id=p) for p in "BBAAC"], dense_scores=lambda q: np.ones(5))
        with mock.patch.object(V, "load", return_value=index):
            self.assertEqual([p for p, _ in V.search("q", "toy", 3)], ["B", "A", "C"])


class Filtered(VectorCase):
    def test_resolve_names_companies_and_year_labels(self):
        found = V.resolve("How did Chevron's stake in Angola change in 2023?", DS)
        self.assertEqual(found["companies"], ["CVX"])
        self.assertEqual(found["fiscal_year_labels"], [2022, 2023, 2024])
        self.assertEqual(V.resolve("Chevron in 2025", DS)["fiscal_year_labels"], [2024])  # only labels present

    def test_year_filter_keeps_the_label_one_year_earlier(self):
        out = [p for p, _ in V.search_filtered("Chevron Angola LNG interest in 2024", DS, 6)]
        self.assertEqual(out[0], "CVX_2023_a")  # a 2024 question can need the 2023-labelled file

    def test_filter_ranks_only_named_companies_first(self):
        out = [p for p, _ in V.search_filtered("Sabal Trail Transmission stake held by Duke Energy and NextEra Energy", DS, 7)]
        self.assertEqual(set(out[:2]), {"DUK_2023_a", "NEE_2023_a"})

    def test_short_filtered_pool_is_filled_from_unfiltered_dense(self):
        out = [p for p, _ in V.search_filtered("Chevron Angola LNG interest in 2025", DS, 6)]
        self.assertEqual(len(out), 6)
        self.assertEqual(out[0], "CVX_2024_a")  # the 2024 label is the only CVX passage in the filter
        self.assertEqual(len(set(out)), 6)

    def test_scores_are_rank_order(self):
        scores = [s for _, s in V.search_filtered("Disney segments", DS, 4)]
        self.assertEqual(scores, [1.0, 0.5, 1 / 3, 0.25])


class IndexLifecycle(VectorCase):
    def test_changed_corpus_rebuilds(self):
        X.load(DS)
        with open(self.corpus, "a") as f:
            f.write(json.dumps(row("GM_2024_a", "GM", 2024, "General Motors Cruise autonomous vehicles.")) + "\n")
        X._loaded.clear()
        self.assertIn("GM_2024_a", {c.passage_id for c in X.load(DS).chunks})

    def test_build_reads_and_writes_under_a_given_root(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other)
        (other / "data" / DS).mkdir(parents=True)
        (other / "data" / DS / "corpus.jsonl").write_text(json.dumps(ROWS[0]) + "\n")
        meta = X.build(DS, log=lambda m: None, root=other)
        self.assertEqual((meta["passages"], meta["corpus_sha256"]), (1, X.sha256(other / "data" / DS / "corpus.jsonl")))
        self.assertTrue((X.index_dir(DS, root=other) / "meta.json").is_file())
        self.assertEqual(json.loads((X.index_dir(DS) / "meta.json").read_text())["passages"], len(ROWS))  # CROSSHOLD_ROOT's untouched

    def test_existing_records_the_built_index_without_embedding(self):
        with mock.patch.object(X.Embedder, "embed", side_effect=AssertionError("existing() must not embed")):
            meta = X.existing(DS)
        self.assertEqual({k: meta[k] for k in self.meta}, self.meta)
        self.assertTrue(meta["reused"])
        folder = X.index_dir(DS)
        self.assertEqual(meta["files_sha256"]["embeddings.npy"], X.sha256(folder / "embeddings.npy"))
        self.assertEqual(set(meta["files_sha256"]), {"embeddings.npy", "chunks.jsonl", "meta.json"})

    def test_existing_refuses_a_missing_or_stale_index(self):
        with open(self.corpus, "a") as f:
            f.write(json.dumps(row("GM_2024_a", "GM", 2024, "General Motors Cruise autonomous vehicles.")) + "\n")
        with self.assertRaises(RuntimeError):
            X.existing(DS)
        (X.index_dir(DS) / "meta.json").unlink()
        with self.assertRaises(RuntimeError):
            X.existing(DS)

    def test_ingest_records_the_existing_index_by_entry_point(self):
        from engine import ingest
        with mock.patch.dict(os.environ, {"CROSSHOLD_VECTOR_BUILD": "engine.vector:existing"}):
            record = ingest.build_vector_index(DS, self.tmp)
        self.assertEqual((record["status"], record["entry_point"]), ("built", "engine.vector:existing"))
        self.assertTrue(record["result"]["reused"])
        self.assertEqual(record["result"]["corpus_sha256"], X.sha256(self.corpus))

    def test_no_auto_build_raises(self):
        (X.index_dir(DS) / "meta.json").unlink()
        X._loaded.clear()
        with self.assertRaises(RuntimeError):
            X.load(DS, auto_build=False)


class History(VectorCase):
    def rows(self):
        return {r["passage_id"]: r for r in ROWS}

    def test_periods_by_filing_with_topic_ranked_extracts(self):
        from engine.vector.history import history
        rows = {**self.rows(), "XOM_2023_b": row("XOM_2023_b", "XOM", 2023, "ExxonMobil paid dividends. Refining margins fell sharply.")}
        self.corpus_file_rows(rows)
        periods = history(DS, "XOM", "Qatar LNG capacity", "2024-01-31", rows)
        self.assertEqual([p["fiscal_year"] for p in periods], [2023, 2024])
        self.assertEqual(periods[0]["disclosures"][0]["passage_id"], "XOM_2023_a")
        self.assertEqual(periods[0]["disclosures"][0]["summary"], ROWS[0]["text"])  # verbatim sentence
        self.assertIsNone(periods[0]["public_as_of"])                                 # no filing date in this dataset

    def test_a_filing_that_never_mentions_the_topic_has_no_disclosures(self):
        from engine.vector.history import history, mentions
        rows = {**self.rows(), "XOM_2023_b": row("XOM_2023_b", "XOM", 2023, "ExxonMobil paid dividends. Refining margins fell sharply.")}
        self.corpus_file_rows(rows)
        periods = history(DS, "XOM", "refining margins", None, rows)
        by_year = {p["fiscal_year"]: [d["passage_id"] for d in p["disclosures"]] for p in periods}
        self.assertEqual(by_year[2023], ["XOM_2023_b"])
        self.assertEqual(by_year[2024], [])
        self.assertTrue(mentions("Share repurchases rose.", {"share", "repurchase"}))
        self.assertFalse(mentions("Common stock, par value.", {"share", "repurchase"}))
        self.assertTrue(mentions("LNG capacity grew.", {"qatar", "lng", "capacity"}))

    def test_extract_is_a_verbatim_sentence_and_skips_tables(self):
        from engine.vector.history import extract
        text = "| a | b |\n| 1 | 2 |\nRevenue grew in the Parks and Experiences group. Disney reorganized its segments in 2023 into three groups."
        self.assertEqual(extract(text, "segments"), "Disney reorganized its segments in 2023 into three groups.")
        self.assertEqual(extract(text, None), "Revenue grew in the Parks and Experiences group.")

    def corpus_file_rows(self, rows):
        self.corpus.write_text("".join(json.dumps(r) + "\n" for r in rows.values()))
        X._loaded.clear()


class ThroughTheArmAdapter(VectorCase):
    def test_both_arms_return_contract_results(self):
        for arm, fn in (("vector", V.search), ("vector_filtered", V.search_filtered)):
            retrieve = make_vector_retriever(arm, search=fn, corpus_file=str(self.corpus))
            result = retrieve("Qatar LNG ExxonMobil 2023", DS, 3, 6000)
            self.assertEqual(set(result), {"passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"})
            self.assertLessEqual(len(result["passage_ids"]), 3)
            self.assertEqual(result["graph_paths"], [])
            self.assertTrue(result["passage_ids"][0].startswith("XOM_"), arm)


if __name__ == "__main__":
    unittest.main()
