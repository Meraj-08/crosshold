"""LEXICAL STAND-IN for the vector index. Offline runs and tests only; never an arm.

BM25 over the same pieces every system indexes (header + piece text). It exists so hybrid and
hybrid_no_walk can run before engine/vector/ exists. `is_stand_in = True`: the arm factory refuses
it unless the caller passes allow_stand_in=True, which only engine.hybrid.offline and tests do.
"""
from __future__ import annotations

import math
from collections import Counter

from engine.extraction.prepare import split_passage
from engine.graph.entry import content_tokens


class LexicalStandIn:
    is_stand_in = True
    name = "lexical-stand-in (not an arm)"

    def __init__(self, corpus_rows: dict[str, dict], k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs: list[tuple[str, Counter, int]] = []
        df: Counter = Counter()
        for pid in sorted(corpus_rows):
            for piece in split_passage(corpus_rows[pid]):
                toks = content_tokens(piece.indexed_text)
                tf = Counter(toks)
                self.docs.append((piece.piece_id, tf, len(toks)))
                df.update(tf.keys())
        n = max(len(self.docs), 1)
        self.avg = sum(d[2] for d in self.docs) / n
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def __call__(self, query: str, dataset: str, k: int) -> list[tuple[str, float]]:  # noqa: ARG002
        q = [t for t in dict.fromkeys(content_tokens(query)) if t in self.idf]
        scored = []
        for pid, tf, length in self.docs:
            s = 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self.avg))
            if s > 0:
                scored.append((-s, pid))
        scored.sort()
        return [(pid, -s) for s, pid in scored[:k]]
