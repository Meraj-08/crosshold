"""SUPPLEMENTARY Fin-RATE only. One query-selected span per ranked parent section."""
from __future__ import annotations

import math
from collections import Counter
from functools import lru_cache

from engine.generation.context import estimate_tokens, passage_text, ranked_text
from engine.graph.entry import STOPWORDS, content_tokens, tokens

VERSION = "finrate-bm25-v1"


def validate(dataset, version):
    if dataset != "finrate" or version != VERSION:
        raise ValueError("windowing requires dataset=finrate and " + VERSION)


def offsets(text):
    """Half-open Unicode offsets. Prefer paragraph, line, then word ends in the final 400 chars."""
    start = 0
    while True:
        end = min(start + 2000, len(text))
        if end < len(text):
            for sep in ("\n\n", "\n", " "):
                at = text.rfind(sep, start + 1600, end)
                if at >= 0:
                    end = at + len(sep)
                    break
        yield start, end
        if end == len(text):
            break
        start = end - 240


@lru_cache(maxsize=2048)
def _index(text):
    """Within-section BM25 (k1=1.2, b=.75). Cache only text-derived statistics."""
    windows, df = [], Counter()
    for start, end in offsets(text):
        tf = Counter(t for t in tokens(text[start:end]) if t not in STOPWORDS)
        df.update(tf.keys())
        windows.append((start, end, tf, sum(tf.values())))
    n = len(windows)
    avg = sum(w[3] for w in windows) / n or 1
    idf = {t: math.log1p((n - count + .5) / (count + .5)) for t, count in df.items()}
    return windows, avg, idf


def best(text, terms):
    if len(text) <= 2000:
        return 0, len(text)
    windows, avg, idf = _index(text)

    def score(window):
        _, _, tf, length = window
        norm = 1.2 * (.25 + .75 * length / avg)
        return sum(idf[t] * 2.2 * tf[t] / (tf[t] + norm) for t in terms if t in tf)

    return max(windows, key=score)[:2]  # first maximum wins


def select(question, ranked, rows, top_k, budget):
    terms = content_tokens(question)
    ids, windows, texts, used = [], [], [], 0
    for pid in dict.fromkeys(ranked):
        if len(ids) >= top_k:
            break
        row = rows[pid]
        validate(row["dataset"], VERSION)
        start, end = best(row["text"], terms)
        text = passage_text(dict(row, text=row["text"][start:end]))
        cost = estimate_tokens(ranked_text(len(ids) + 1, text))
        if used + cost > budget:
            continue
        used += cost
        ids.append(pid)
        windows.append(f"{pid}@{start}:{end}")
        texts.append(text)
    return dict(passage_ids=ids, passages=texts, window_ids=windows, window_version=VERSION, tokens=used)


def resolve(retrieval, corpus, budget):
    """Rehydrate cached spans from the original sections without trusting cached text."""
    ids = retrieval["passage_ids"]
    rows, used = [], 0
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate parent")
    for pid, wid in zip(ids, retrieval["window_ids"], strict=True):
        parent, _, span = wid.rpartition("@")
        row = corpus[pid]
        validate(row["dataset"], retrieval["window_version"])
        start, end = map(int, span.split(":"))
        if parent != pid or (start, end) not in offsets(row["text"]):
            raise ValueError("invalid window ID")
        rows.append(dict(row, text=row["text"][start:end]))
        used += estimate_tokens(ranked_text(len(rows), passage_text(rows[-1])))
    if used != retrieval["tokens"] or used > budget:
        raise ValueError("invalid window budget")
    return rows
