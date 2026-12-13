"""Passage text and token budget, identical for every arm.

Text: each returned passage is the engine header line, a newline, and the stored passage text with
runs of spaces and tabs collapsed to one space (the corpus pads its tables with thousands of spaces;
pipes, headers, units and numbers are untouched). Every arm returns this same text for a passage.

Tokens: estimated as ceil(characters / 4) of that text. No tokenizer is available offline; the
estimate is the same for every arm, so the budget is applied identically.

Budget rule: walk the arm's ranking best first; take a passage when fewer than top_k are taken and
it fits in what is left of token_budget; a passage that does not fit is skipped (never cut) and the
walk goes on to the next one. `tokens` in the result is the sum over the returned passages.
"""
from __future__ import annotations

import math
import re

from engine.extraction.prepare import header

CHARS_PER_TOKEN = 4
_RUNS = re.compile(r"[ \t]+")


def passage_text(row: dict) -> str:
    body = _RUNS.sub(" ", row["text"])
    return f"{header(row['company'], row.get('fiscal_year'), row.get('filing_type'))}\n{body}"


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def apply_budget(ranked: list[str], texts: dict[str, str], top_k: int, token_budget: int) -> tuple[list[str], int]:
    taken: list[str] = []
    used = 0
    for pid in ranked:
        if len(taken) >= top_k:
            break
        cost = estimate_tokens(texts[pid])
        if used + cost > token_budget:
            continue
        taken.append(pid)
        used += cost
    return taken, used
