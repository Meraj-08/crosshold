"""/history from the vector index: a company's disclosures on a topic, filing by filing. No model call.

For each filing of the company (fiscal-year label, filing date, form), its passages are ranked for the topic
by reciprocal rank fusion of dense and BM25 chunk scores (the same two signals as vector_filtered, without
the reranker), and the best PER_PERIOD are returned. Each disclosure's `summary` is an extract, not a
generated summary: the sentence of the passage that best matches the topic, verbatim, cut at MAX_EXTRACT
characters. Without a topic, passages keep corpus order and the extract is the passage's first sentence.

With a topic, only passages that mention it are disclosures: they contain every topic word (singular forms,
stopwords dropped), or at least half of them for a topic of three or more words. A filing without one keeps its
place in the timeline with no disclosures, so a 10-Q or 8-K that never mentions the topic does not show its cover page.

Response shape: backend/engine.py, Engine.history.
"""
from __future__ import annotations

import re

import numpy as np

from engine.graph.entry import content_tokens

from .index import load

PER_PERIOD = 3
MAX_EXTRACT = 280
RRF_K = 60

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'$])")


def _sort_key(key):
    year, date, form = key
    return (year is None, year or 0, date is None, date or "", form or "")


def _clean(line: str) -> str:
    """A prose line without markdown heading marks or a leading footnote number such as "(3)"."""
    return re.sub(r"^\s*(?:\(\d+\)\s*)?#*\s*", "", line)


def _table_caption(text: str) -> str | None:
    """For a passage that is only a table: "Table: " and the row labels of its first rows."""
    labels = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        label = next((c for c in cells if c and not re.fullmatch(r"[-:$\d.,()% ]+", c)), None)
        if label and label not in labels:
            labels.append(label)
        if len(labels) == 4:
            break
    return "Table: " + "; ".join(labels) if labels else None


def extract(text: str, topic: str | None) -> str:
    """The sentence of `text` that best matches the topic, verbatim. Table rows are skipped; a passage
    that is only a table gets "Table: " and its first row labels."""
    prose = " ".join(_clean(line) for line in text.splitlines() if line.strip() and not line.lstrip().startswith("|"))
    sentences = [s.strip() for s in _SENTENCE.split(re.sub(r"\s+", " ", prose)) if len(s.split()) >= 6]
    if not sentences:
        return _table_caption(text) or re.sub(r"\s+", " ", prose or text).strip()[:MAX_EXTRACT]
    best = sentences[0]
    if topic:
        want = set(content_tokens(topic))
        scored = [(len(want & set(content_tokens(s))), -i, s) for i, s in enumerate(sentences)]
        top = max(scored)
        if top[0] > 0:
            best = top[2]
    return best if len(best) <= MAX_EXTRACT else best[: MAX_EXTRACT - 1].rstrip() + "…"


def mentions(text: str, want: set[str]) -> bool:
    """Whether a passage mentions the topic: every topic word, or half of them for three or more."""
    need = len(want) if len(want) <= 2 else -(-len(want) // 2)
    return len(want & set(content_tokens(text))) >= need


def history(dataset: str, company: str, topic: str | None, as_of: str | None, corpus: dict[str, dict] | None) -> list[dict]:
    rows = [p for p in (corpus or {}).values() if p.get("company") == company]
    filings: dict[tuple, list[dict]] = {}
    for p in rows:
        filings.setdefault((p.get("fiscal_year"), p.get("filing_date"), p.get("filing_type")), []).append(p)

    rank: dict[str, float] = {}
    if topic and rows:
        index = load(dataset)
        mask = index.chunk_mask([company], None)
        fused: dict[str, float] = {}
        for scores in (index.dense_scores(topic), index.bm25.scores(topic)):
            idx = np.flatnonzero(mask)
            order = idx[np.lexsort((idx, -scores[idx]))]
            seen: set[str] = set()
            for i in order:
                pid = index.chunks[int(i)].passage_id
                if pid in seen:
                    continue
                fused[pid] = fused.get(pid, 0.0) + 1.0 / (RRF_K + len(seen) + 1)
                seen.add(pid)
        rank = fused

    periods = []
    for key in sorted(filings, key=_sort_key):
        year, date, form = key
        passages = filings[key]
        if rank:
            passages = sorted(passages, key=lambda p: (-rank.get(p["passage_id"], 0.0), p["passage_id"]))
        want = set(content_tokens(topic)) if topic else set()
        if want:
            passages = [p for p in passages if mentions(p["text"], want)]
        periods.append({
            "fiscal_year": year, "filing_type": form, "filing_date": date,
            "public_as_of": None if as_of is None or date is None else date <= as_of,
            "disclosures": [{"passage_id": p["passage_id"], "summary": extract(p["text"], topic)} for p in passages[:PER_PERIOD]],
        })
    return periods
