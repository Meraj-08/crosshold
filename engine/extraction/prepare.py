"""Passage preparation, identical for every system: header line, splitting, prose view.

Header (contracts section 1): every piece starts with one line,
    [Company: DIS | Fiscal year: FY2023 | Form 10-K]
followed by a newline and the piece's text. The stored passage text is never edited: a piece is an
exact slice of it, and the slices of one passage joined in order give back the original text.

Splitting rule:
- Length is measured in *effective* characters: a run of spaces or tabs counts as one. The corpus
  pads its markdown tables with spaces (the largest passage, 126,246 characters, is about 15,000
  effective), so raw length says little about tokens.
- A passage up to MAX_PIECE_CHARS (6,000) effective characters is one piece. About 300 of the 2,143
  are longer.
- A longer passage is cut at the last paragraph break (blank line) before the limit, else the last
  line break (a table is cut between rows), else the last space, never before half the limit, else
  hard at the limit. Repeat on the rest.
- Every piece keeps the benchmark passage_id; piece_id is "<passage_id>#<n>", n from 0. Retrieval
  maps a piece back to its passage_id, so scoring uses the benchmark's ids unchanged.

6,000 effective characters is about 1,500 tokens: it fits every common embedding model's input
and keeps one extraction call small enough that the model does not skip facts.

Prose view (extraction only): table lines (starting with "|") are removed, whitespace runs are
collapsed, and the header is kept. Tables stay in the stored text; the graph is built from prose.
A piece with less than MIN_PROSE_CHARS of prose gets no model call.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

MAX_PIECE_CHARS = 6000
MIN_PROSE_CHARS = 200

_HSPACE = " \t"
_RUNS = re.compile(r"[ \t]+")
_BLANKS = re.compile(r"\n{3,}")


def effective_len(text: str) -> int:
    """Length with each run of spaces or tabs counted as one character."""
    return len(_RUNS.sub(" ", text))


def header(company: str, fiscal_year: int | None, filing_type: str | None) -> str:
    """The shared header line that indexes and context show. An unknown fiscal year (SUPPLEMENTARY Fin-RATE) is
    left out rather than shown as 'unknown', as engine/generation/context.py does. Passages with a year are unchanged."""
    if fiscal_year is None:
        return f"[Company: {company} | Form {filing_type or 'unknown'}]"
    return f"[Company: {company} | Fiscal year: FY{int(fiscal_year)} | Form {filing_type or 'unknown'}]"


def extraction_header(company: str, fiscal_year: int | None, filing_type: str | None) -> str:
    """The header inside the extraction prompt, frozen as it was when the Fin-RATE graph was extracted. The
    extraction cache is keyed by the exact prompt, so changing this line would re-run (and re-pay) every call.
    Identical to header() whenever the fiscal year is known."""
    year = f"FY{int(fiscal_year)}" if fiscal_year is not None else "unknown"
    return f"[Company: {company} | Fiscal year: {year} | Form {filing_type or 'unknown'}]"


def _limit_index(text: str, start: int, max_chars: int) -> int:
    """Raw index in text where the slice from start reaches max_chars effective characters."""
    count, prev_space = 0, False
    for i in range(start, len(text)):
        space = text[i] in _HSPACE
        if not (space and prev_space):
            count += 1
            if count > max_chars:
                return i
        prev_space = space
    return len(text)


def split_offsets(text: str, max_chars: int = MAX_PIECE_CHARS) -> list[tuple[int, int]]:
    """Cut text into contiguous (start, end) slices of at most max_chars effective characters."""
    if max_chars < 2:
        raise ValueError("max_chars must be at least 2")
    bounds: list[tuple[int, int]] = []
    start = 0
    while start < len(text):
        limit = _limit_index(text, start, max_chars)
        if limit >= len(text):
            bounds.append((start, len(text)))
            break
        floor = start + (limit - start) // 2
        cut = -1
        for sep in ("\n\n", "\n", " "):
            at = text.rfind(sep, floor, limit)
            if at != -1:
                cut = at + len(sep)
                break
        if cut <= start:
            cut = limit
        bounds.append((start, cut))
        start = cut
    # A whitespace-only tail joins the piece before it when the result still fits.
    if len(bounds) > 1 and not text[bounds[-1][0] :].strip():
        merged = (bounds[-2][0], bounds[-1][1])
        if effective_len(text[merged[0] : merged[1]]) <= max_chars:
            bounds[-2:] = [merged]
    return bounds or [(0, 0)]


def prose_of(text: str) -> str:
    """The text without table lines, whitespace runs collapsed. Used only as model input."""
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("|")]
    out = "\n".join(_RUNS.sub(" ", line).strip() for line in lines)
    return _BLANKS.sub("\n\n", out).strip()


@dataclass(frozen=True)
class Piece:
    passage_id: str
    piece: int
    pieces: int
    company: str
    fiscal_year: int | None
    filing_type: str | None
    start: int
    end: int
    text: str  # exact slice of the stored passage text

    @property
    def piece_id(self) -> str:
        return f"{self.passage_id}#{self.piece}"

    @property
    def header(self) -> str:
        return header(self.company, self.fiscal_year, self.filing_type)

    @property
    def indexed_text(self) -> str:
        """What every system indexes: header line, newline, original slice."""
        return f"{self.header}\n{self.text}"

    @property
    def prose(self) -> str:
        return prose_of(self.text)

    @property
    def needs_extraction(self) -> bool:
        return len(self.prose) >= MIN_PROSE_CHARS

    @property
    def extraction_input(self) -> str:
        return f"{extraction_header(self.company, self.fiscal_year, self.filing_type)}\n{self.prose}"


def split_passage(passage: dict, max_chars: int = MAX_PIECE_CHARS) -> list[Piece]:
    pid = passage["passage_id"]
    if "#" in pid:
        raise ValueError(f"passage_id contains '#', which piece ids reserve: {pid!r}")
    text = passage["text"]
    bounds = split_offsets(text, max_chars)
    return [
        Piece(
            passage_id=pid,
            piece=i,
            pieces=len(bounds),
            company=passage["company"],
            fiscal_year=passage.get("fiscal_year"),
            filing_type=passage.get("filing_type"),
            start=s,
            end=e,
            text=text[s:e],
        )
        for i, (s, e) in enumerate(bounds)
    ]


def passage_of(piece_id: str) -> str:
    """Benchmark passage_id of a piece id."""
    return piece_id.rsplit("#", 1)[0]


def load_corpus(path: str | Path) -> dict[str, dict]:
    corpus: dict[str, dict] = {}
    with open(path) as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                corpus[row["passage_id"]] = row
    return corpus


def read_ids(path: str | Path) -> list[str]:
    """Passage ids from a JSON list, a JSON object with "passage_ids", or one id per line."""
    raw = Path(path).read_text()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        data = data.get("passage_ids")
    if isinstance(data, list):
        ids = [str(x) for x in data]
    elif data is None:
        ids = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    else:
        raise ValueError(f"{path}: expected a list of passage ids or {{'passage_ids': [...]}}")
    return list(dict.fromkeys(ids))
