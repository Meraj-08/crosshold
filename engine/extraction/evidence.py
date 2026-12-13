"""Match OCR-damaged prose while returning only exact substrings of the stored passage."""
from __future__ import annotations

import html
import re
import unicodedata

# Keep offsets through entity decoding, ligatures, decomposed accents and case folding.
_UNIT = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z]+);|.[\u0300-\u036f]*", re.DOTALL)
_PUNCT = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "‐": "-", "‑": "-",
                        "–": "-", "—": "-", "−": "-", "\u00ad": "", "\u200b": ""})
_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])|\n\s*\n")
_TABLE = re.compile(r"(?m)^[ \t]*\|[^\n]*")


def _index(text: str) -> tuple[str, list[tuple[int, int]]]:
    chars, offsets = [], []
    for unit in _UNIT.finditer(text):
        decoded = html.unescape(unit.group()) if unit.group().startswith("&") else unit.group()
        for char in unicodedata.normalize("NFKC", decoded).casefold().translate(_PUNCT):
            if char.isspace():
                continue
            # Remove only alphabetic hyphenation. Keep numeric signs, ranges and decimals.
            if char.isalpha() and len(chars) >= 2 and chars[-1] == "-" and chars[-2].isalpha():
                chars.pop()
                offsets.pop()
            if char.isdigit() and chars and chars[-1].isdigit() and offsets[-1][1] < unit.start():
                chars.append(" ")
                offsets.append((offsets[-1][1], unit.start()))
            chars.append(char)
            offsets.append(unit.span())
    return "".join(chars), offsets


def _partial_number(text: str, left: int, right: int) -> bool:
    # A bare substring such as "5%" in "7.5%" must not become evidence.
    if text[left].isdigit() and left:
        if text[left - 1] in "-−+":
            return True
        if left >= 2 and text[left - 1] in ".," and text[left - 2].isdigit():
            return True
    return (text[right - 1].isdigit() and right + 1 < len(text)
            and text[right] in ".," and text[right + 1].isdigit())


class EvidenceText:
    def __init__(self, text: str):
        self.text = text
        # Never verify a model quote against a table omitted from its input or across a table.
        self.blocks = []
        start = 0
        for table in _TABLE.finditer(text):
            if table.start() > start:
                self.blocks.append((start, table.start(), *_index(text[start:table.start()])))
            start = table.end()
        if start < len(text):
            self.blocks.append((start, len(text), *_index(text[start:])))

    def match(self, quote: str, *, metric: bool = False) -> str | None:
        needle, _ = _index(quote)
        if not needle:
            return None
        for base, limit, source, offsets in self.blocks:
            at = source.find(needle)
            while at >= 0:
                left = base + offsets[at][0]
                right = base + offsets[at + len(needle) - 1][1]
                # Reject substrings of larger words or numbers.
                cuts_left = left > base and self.text[left - 1].isalnum() and self.text[left].isalnum()
                cuts_right = right < limit and self.text[right].isalnum() and self.text[right - 1].isalnum()
                if not (cuts_left or cuts_right or _partial_number(self.text, left, right)):
                    if metric:
                        # Keep exclusions, adjustments and multiple periods together on this source.
                        start, end = base, limit
                        for boundary in _BREAK.finditer(self.text, base, limit):
                            if boundary.end() <= left:
                                start = boundary.end()
                            elif boundary.start() >= right:
                                end = boundary.start()
                                break
                        left, right = start, end
                    return self.text[left:right].strip()
                at = source.find(needle, at + 1)
        return None
