"""The dense index and the keyword index of one dataset, built from the corpus every system reads.

Chunks
    Each passage is cut with the shared splitting rule (engine/extraction/prepare.py, split_offsets) at
    CHUNK_CHARS effective characters, then bounded by tokens: a chunk whose indexed text is longer than
    MAX_CHUNK_TOKENS (the embedding model's 512-token window, counted with the model's own tokenizer,
    special tokens included) is cut again at a smaller character budget until it fits, so no chunk is
    truncated by the model. Number-heavy tables run well past 400 tokens per 1,600 characters. Every chunk
    is indexed as the shared header line, a newline and an exact slice of the passage text: the same text
    every system indexes (contracts section 1). Chunks are internal: search returns benchmark passage ids,
    each passage scored by its best chunk.

Dense
    EMBED_MODEL through fastembed (ONNX, local, no API call, no spend). Vectors are L2-normalised, so
    a dot product is cosine similarity. Queries get the model's retrieval instruction, chunks do not.

Keyword
    BM25 (k1 1.2, b 0.75) over the same chunks, tokenised with engine.graph.entry.content_tokens, the
    tokenizer the rest of the engine uses.

Storage
    .cache/vector/<dataset>/<model slug>/: embeddings.npy, chunks.jsonl and meta.json. meta.json holds
    the corpus checksum, the model, the chunk size and token limit, the longest chunk in tokens and the
    build time; an index whose corpus checksum differs from the current corpus is never used.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from engine.extraction.prepare import effective_len, header, split_offsets
from engine.graph.entry import content_tokens

ROOT = Path(__file__).resolve().parents[2]
EMBED_MODEL = os.environ.get("CROSSHOLD_EMBED_MODEL", "BAAI/bge-base-en-v1.5")
# bge v1.5 retrieval instruction, added to queries only (the model card's recommendation)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
CHUNK_CHARS = 1600
MAX_CHUNK_TOKENS = 512  # the embedding model's window; longer input is truncated by the model
MIN_CHUNK_CHARS = 64    # floor of the re-split: a piece this short is kept even if it is over the limit
INDEX_VERSION = 2
BATCH = 32


def data_root() -> Path:
    return Path(os.environ.get("CROSSHOLD_ROOT") or ROOT)


def corpus_path(dataset: str, root: Path | None = None) -> Path:
    return (root or data_root()) / "data" / dataset / "corpus.jsonl"


def index_dir(dataset: str, model: str = EMBED_MODEL, root: Path | None = None) -> Path:
    return (root or data_root()) / ".cache" / "vector" / dataset / model.replace("/", "__")


def model_cache_dir() -> str:
    return str(ROOT / ".cache" / "fastembed")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_corpus(path: Path) -> list[dict]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


@dataclass(frozen=True)
class Chunk:
    passage_id: str
    n: int
    company: str
    fiscal_year: int | None
    text: str  # header line + newline + exact slice of the passage text


def _chunk_text(head: str, piece: str) -> str:
    return f"{head}\n{piece.strip()}"


def _bounded_offsets(text: str, head: str, max_chars: int, count_tokens, max_tokens: int) -> list[tuple[int, int]]:
    """split_offsets, then every piece whose chunk text is over max_tokens cut again at a smaller budget."""
    bounds = split_offsets(text, max_chars)
    if count_tokens is None:
        return bounds
    out: list[tuple[int, int]] = []
    for (start, end), tokens in zip(bounds, count_tokens([_chunk_text(head, text[s:e]) for s, e in bounds])):
        length = effective_len(text[start:end])
        if tokens <= max_tokens or length <= MIN_CHUNK_CHARS:
            out.append((start, end))
            continue
        # a budget scaled to the piece's tokens per character, always below its length so it is cut
        smaller = max(MIN_CHUNK_CHARS, min(length - 1, length * max_tokens * 9 // (tokens * 10)))
        out += [(start + s, start + e) for s, e in _bounded_offsets(text[start:end], head, smaller, count_tokens, max_tokens)]
    return out


def chunk_corpus(rows: list[dict], max_chars: int = CHUNK_CHARS, count_tokens=None,
                 max_tokens: int = MAX_CHUNK_TOKENS) -> list[Chunk]:
    """Chunks of every passage, in passage-id order. count_tokens (list of chunk texts -> list of token counts, the
    embedding model's own count of the full indexed text) bounds each chunk by max_tokens; without it, by characters only."""
    chunks: list[Chunk] = []
    for row in sorted(rows, key=lambda r: r["passage_id"]):
        head = header(row["company"], row.get("fiscal_year"), row.get("filing_type"))
        text = row["text"]
        n = 0
        for start, end in _bounded_offsets(text, head, max_chars, count_tokens, max_tokens):
            piece = text[start:end]
            if not piece.strip() and n > 0:
                continue
            chunks.append(Chunk(row["passage_id"], n, row["company"], row.get("fiscal_year"), _chunk_text(head, piece)))
            n += 1
    return chunks


class BM25:
    def __init__(self, texts: list[str], k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf: list[Counter] = []
        self.lengths = np.zeros(len(texts), dtype=np.float32)
        self.postings: dict[str, list[int]] = {}
        df: Counter = Counter()
        for i, text in enumerate(texts):
            toks = content_tokens(text)
            tf = Counter(toks)
            self.tf.append(tf)
            self.lengths[i] = len(toks)
            for t in tf:
                self.postings.setdefault(t, []).append(i)
            df.update(tf.keys())
        n = max(len(texts), 1)
        self.avg = float(self.lengths.mean()) if len(texts) else 1.0
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: str) -> np.ndarray:
        out = np.zeros(len(self.tf), dtype=np.float32)
        norm = self.k1 * (1 - self.b + self.b * self.lengths / self.avg)
        for t in dict.fromkeys(content_tokens(query)):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.postings[t]:
                f = self.tf[i][t]
                out[i] += idf * f * (self.k1 + 1) / (f + norm[i])
        return out


class Embedder:
    """fastembed model, loaded once per process. Thread-safe."""

    _lock = threading.Lock()
    _models: dict[str, object] = {}
    _counters: dict[str, object] = {}

    def __init__(self, model: str = EMBED_MODEL) -> None:
        self.model_name = model

    def _model(self):
        with self._lock:
            if self.model_name not in self._models:
                from fastembed import TextEmbedding

                self._models[self.model_name] = TextEmbedding(self.model_name, cache_dir=model_cache_dir())
            return self._models[self.model_name]

    def embed(self, texts: list[str], batch_size: int = BATCH) -> np.ndarray:
        model = self._model()
        with self._lock:
            vecs = np.asarray(list(model.embed(texts, batch_size=batch_size)), dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.maximum(norms, 1e-12)

    def count_tokens(self, texts: list[str]) -> list[int]:
        """Tokens per text as the model reads it before truncation: special tokens included, no padding.
        Counted with a copy of the model's own tokenizer (fastembed truncates and pads the one it embeds with)."""
        model = self._model()
        with self._lock:
            if self.model_name not in self._counters:
                from tokenizers import Tokenizer

                tokenizer = Tokenizer.from_str(model.model.tokenizer.to_str())
                tokenizer.no_truncation()
                tokenizer.no_padding()
                self._counters[self.model_name] = tokenizer
            tokenizer = self._counters[self.model_name]
        return [len(e.ids) for e in tokenizer.encode_batch(texts)]

    def query(self, text: str) -> np.ndarray:
        return self.embed([QUERY_PREFIX + text])[0]


class VectorIndex:
    def __init__(self, dataset: str, chunks: list[Chunk], vectors: np.ndarray, meta: dict) -> None:
        self.dataset, self.chunks, self.vectors, self.meta = dataset, chunks, vectors, meta
        self.bm25 = BM25([c.text for c in chunks])
        self.embedder = Embedder(meta["model"])
        self.passage_company = {c.passage_id: c.company for c in chunks}
        self.passage_year = {c.passage_id: c.fiscal_year for c in chunks}
        self.fiscal_years = sorted({c.fiscal_year for c in chunks if c.fiscal_year is not None})

    def chunk_mask(self, companies: list[str] | None, years: list[int] | None) -> np.ndarray:
        mask = np.ones(len(self.chunks), dtype=bool)
        if companies:
            allowed = set(companies)
            mask &= np.array([c.company in allowed for c in self.chunks])
        if years:
            allowed_y = set(years)
            mask &= np.array([c.fiscal_year in allowed_y for c in self.chunks])
        return mask

    def dense_scores(self, query: str) -> np.ndarray:
        return self.vectors @ self.embedder.query(query)


def build(dataset: str, model: str = EMBED_MODEL, log=lambda m: print(m, file=sys.stderr), *, root: Path | None = None) -> dict:
    """Embed every chunk of the corpus and write the index. Returns its meta (recorded by make ingest).
    root: where data/ and .cache/ are; default data_root() (CROSSHOLD_ROOT or the repository)."""
    root = Path(root) if root is not None else None
    corpus = corpus_path(dataset, root)
    if not corpus.is_file():
        raise FileNotFoundError(f"missing {corpus}: run `make freeze DATASET={dataset}` first")
    started = time.perf_counter()
    embedder = Embedder(model)
    chunks = chunk_corpus(read_corpus(corpus), count_tokens=embedder.count_tokens)
    longest = max(embedder.count_tokens([c.text for c in chunks]), default=0)
    log(f"vector index {dataset}: embedding {len(chunks)} chunks with {model} (local, no API call), longest {longest} tokens")
    vectors = embedder.embed([c.text for c in chunks])
    out = index_dir(dataset, model, root)
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "embeddings.npy", vectors)
    with open(out / "chunks.jsonl", "w") as f:
        for c in chunks:
            f.write(json.dumps({"passage_id": c.passage_id, "n": c.n, "company": c.company,
                                "fiscal_year": c.fiscal_year, "text": c.text}) + "\n")
    meta = {"version": INDEX_VERSION, "dataset": dataset, "model": model, "dim": int(vectors.shape[1]),
            "chunk_chars": CHUNK_CHARS, "max_chunk_tokens": MAX_CHUNK_TOKENS, "longest_chunk_tokens": longest,
            "chunks": len(chunks), "passages": len({c.passage_id for c in chunks}),
            "corpus_sha256": sha256(corpus), "query_prefix": QUERY_PREFIX,
            "build_seconds": round(time.perf_counter() - started, 1), "cost_usd": 0.0}
    (out / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    log(f"vector index {dataset}: {meta['chunks']} chunks, {meta['passages']} passages, {meta['build_seconds']} s -> {out}")
    return meta


def _stale(meta: dict | None, corpus_sha256: str | None) -> bool:
    """True when an index's meta does not describe the current corpus and the current chunking rule."""
    return (meta is None or meta.get("corpus_sha256") != corpus_sha256 or meta.get("version") != INDEX_VERSION
            or meta.get("chunk_chars") != CHUNK_CHARS or meta.get("max_chunk_tokens") != MAX_CHUNK_TOKENS)


def existing(dataset: str, model: str = EMBED_MODEL, *, root: Path | None = None) -> dict:
    """The meta of the index already built for the current corpus, with checksums of its files. Never embeds.
    For make ingest after make vector-index: CROSSHOLD_VECTOR_BUILD=engine.vector:existing records the index the
    run used instead of building it again. Raises when the index is missing or was built from another corpus."""
    folder = index_dir(dataset, model, root)
    corpus = corpus_path(dataset, root)
    meta_file = folder / "meta.json"
    meta = json.loads(meta_file.read_text()) if meta_file.is_file() else None
    if _stale(meta, sha256(corpus) if corpus.is_file() else None):
        raise RuntimeError(f"no current vector index for {dataset}: run `make vector-index DATASET={dataset}` first")
    files = {name: sha256(folder / name) for name in ("embeddings.npy", "chunks.jsonl", "meta.json")}
    return {**meta, "reused": True, "files_sha256": files}


_loaded: dict[tuple[str, str], VectorIndex] = {}
_load_lock = threading.Lock()


def load(dataset: str, model: str = EMBED_MODEL, *, auto_build: bool = True) -> VectorIndex:
    """The index for a dataset, built first if it is missing or was built from another corpus."""
    key = (dataset, model)
    with _load_lock:
        if key in _loaded:
            return _loaded[key]
        folder = index_dir(dataset, model)
        meta_file = folder / "meta.json"
        current = sha256(corpus_path(dataset)) if corpus_path(dataset).is_file() else None
        meta = json.loads(meta_file.read_text()) if meta_file.is_file() else None
        if _stale(meta, current):
            if not auto_build:
                raise RuntimeError(f"no current vector index for {dataset}: run `make vector-index DATASET={dataset}`")
            meta = build(dataset, model)
        with open(folder / "chunks.jsonl") as f:
            chunks = [Chunk(**json.loads(line)) for line in f if line.strip()]
        vectors = np.load(folder / "embeddings.npy")
        if len(chunks) != vectors.shape[0]:
            raise RuntimeError(f"{folder}: {len(chunks)} chunks but {vectors.shape[0]} vectors; rebuild the index")
        _loaded[key] = VectorIndex(dataset, chunks, vectors, meta)
        return _loaded[key]
