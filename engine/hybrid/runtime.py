"""Shared state for retrieval: corpus metadata, the open graph, the entity catalog, one event loop.

retrieve() is a plain synchronous function (the runner and backend import it by name), but
SelfGraph is async and its store connection should live across questions. So one background thread
runs an event loop that owns every open graph; retrieve() submits work to it and waits.
"""
from __future__ import annotations

import asyncio
import atexit
import threading
from dataclasses import dataclass, field
from pathlib import Path

from selfgraph import ids as sg_ids

from engine.extraction.prepare import load_corpus, split_passage
from engine.extraction.store import ROOT, open_graph
from engine.graph.entry import EntityCatalog, load_catalog
from engine.hybrid.budget import passage_text


@dataclass
class Corpus:
    rows: dict[str, dict]
    texts: dict[str, str] = field(default_factory=dict)  # passage_id -> returned text
    meta: dict[str, tuple[str, int | None]] = field(default_factory=dict)  # passage_id -> (ticker, label)
    piece_of_version: dict[str, str] = field(default_factory=dict)  # SelfGraph source version -> piece id

    def __post_init__(self) -> None:
        for pid, row in self.rows.items():
            self.texts[pid] = passage_text(row)
            self.meta[pid] = (row["company"], row.get("fiscal_year"))
            for piece in split_passage(row):
                version = sg_ids.source_version_id(piece.piece_id, sg_ids.content_hash(piece.indexed_text.encode()))
                self.piece_of_version[version] = piece.piece_id

    @classmethod
    def load(cls, path: str | Path) -> "Corpus":
        return cls(load_corpus(path))


def corpus_path(dataset: str) -> Path:
    return ROOT / "data" / dataset / "corpus.jsonl"


class Runtime:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, name="crosshold-retrieval", daemon=True)
        self._thread.start()
        self._graphs: dict[tuple[str, str, str], object] = {}
        self._catalogs: dict[tuple[str, str, str], EntityCatalog] = {}
        self._corpora: dict[str, Corpus] = {}
        self._lock = threading.Lock()
        atexit.register(self.close)

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    async def graph(self, store: str, dataset: str, namespace: str | None = None):
        key = (store, dataset, namespace or dataset)
        if key not in self._graphs:
            g = open_graph(store, dataset, namespace)
            await g.__aenter__()
            self._graphs[key] = g
        return self._graphs[key]

    async def catalog(self, store: str, dataset: str, namespace: str | None = None) -> EntityCatalog:
        key = (store, dataset, namespace or dataset)
        if key not in self._catalogs:
            self._catalogs[key] = await load_catalog(await self.graph(store, dataset, namespace))
        return self._catalogs[key]

    def corpus(self, dataset: str, path: str | Path | None = None) -> Corpus:
        key = str(path or corpus_path(dataset))
        with self._lock:
            if key not in self._corpora:
                self._corpora[key] = Corpus.load(key)
            return self._corpora[key]

    def close(self) -> None:
        async def shut():
            for g in self._graphs.values():
                await g.__aexit__(None, None, None)
            self._graphs.clear()

        if self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(shut(), self.loop).result(timeout=30)
            except Exception:  # noqa: BLE001 - best effort at exit
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)


_runtime: Runtime | None = None


def runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = Runtime()
    return _runtime
