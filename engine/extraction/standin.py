"""Stand-in model for dry runs and tests: no network, no credentials, deterministic.

It replaces only the Anthropic SDK object inside CachedAnthropic, so a dry run still goes through
the real cache, usage log, refusal and max_tokens handling in engine/extraction/llm.py. Replies come
from keyword rules over the passage, which is enough to exercise every step of the pipeline; they
say nothing about extraction quality.

Token counts it reports are estimates (characters / 4), not a tokenizer's.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from engine.extraction import llm as llm_module
from engine.extraction.extractor import ExtractedEntity, ExtractedRelation, PassageFacts
from engine.ontology.schema import COMPANIES

STAND_IN_MODEL = "stand-in"
REFUSE_MARKER = "[[stand-in: refuse]]"
FAIL_MARKER = "[[stand-in: cut off]]"

_PLACES = [
    "Permian Basin", "Gulf of Mexico", "Texas", "Qatar", "Kazakhstan", "Nigeria", "Australia", "Alaska",
    "Florida", "Georgia", "Alabama", "Mississippi", "North Carolina", "South Carolina", "Indiana", "Ohio",
    "Kentucky", "Canada", "Norway", "Guyana", "Angola", "Israel", "China", "Mexico", "California",
]
_METRICS = {
    "capital expenditures": "Capital expenditures", "net income": "Net income", "revenues": "Revenues",
    "cash flow": "Operating cash flow", "proved reserves": "Proved reserves", "earnings": "Earnings",
    "operating income": "Operating income", "rate base": "Rate base", "dividends": "Dividends",
}
_RISKS = {
    "climate change": "Climate change", "commodity price": "Commodity price volatility",
    "cyber": "Cybersecurity", "wildfire": "Wildfire liability", "interest rate": "Interest rate changes",
    "inflation": "Inflation", "hurricane": "Severe weather",
}
_INSTRUMENTS = {
    "commercial paper": "Commercial paper", "credit facility": "Revolving credit facility",
    "senior notes": "Senior notes", "derivative": "Derivative instruments", "interest rate swap": "Interest rate swaps",
}
_STAKE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*(?:percent|%)[- ]?(?:owned|interest|nonoperated working interest|working interest)?"
    r"(?:\s+(?:affiliate|interest))?\s*(?:in|of)?\s*(?:the\s+)?((?:[A-Z][\w&.\-]*\s?){1,4})"
)
_ACT = re.compile(r"\b((?:[A-Z][a-z]+\s){1,5}Act)\b")


def _sentence(text: str, at: int) -> str:
    start = max(text.rfind(". ", 0, at) + 2, text.rfind("\n", 0, at) + 1, 0)
    end_dot = text.find(". ", at)
    end_nl = text.find("\n", at)
    ends = [e for e in (end_dot, end_nl) if e != -1]
    end = min(ends) if ends else len(text)
    words = text[start:end].split()
    return " ".join(words[:30])


def stand_in_reply(user: str) -> PassageFacts:
    own = re.search(r"Filing company: (.+?) \(ticker", user)
    company = own.group(1) if own else "Unknown"
    body = user.split('"""', 1)[-1]
    low = body.lower()
    entities: dict[tuple[str, str], ExtractedEntity] = {}
    relations: list[ExtractedRelation] = []

    def ent(name: str, type_: str) -> None:
        entities.setdefault((name, type_), ExtractedEntity(name=name, type=type_))

    def rel(src: str, kind: str, dst: str, at: int) -> None:
        relations.append(ExtractedRelation(source=src, relation=kind, target=dst, quote=_sentence(body, at)))

    for name, _sector, aliases in COMPANIES.values():
        for variant in (name, *aliases):
            if len(variant) > 3 and variant in body and name != company:
                ent(variant, "Company")
                break
    for place in _PLACES:
        if (at := body.find(place)) != -1:
            ent(place, "Place")
            rel(company, "OPERATES_IN", place, at)
    for key, name in _METRICS.items():
        if (at := low.find(key)) != -1:
            ent(name, "FinancialMetric")
            rel(company, "REPORTS_METRIC", name, at)
    for key, name in _RISKS.items():
        if (at := low.find(key)) != -1:
            ent(name, "Risk")
            rel(company, "EXPOSED_TO", name, at)
    for key, name in _INSTRUMENTS.items():
        if (at := low.find(key)) != -1:
            ent(name, "FinancialInstrument")
            rel(company, "HAS_INSTRUMENT", name, at)
    for m in _ACT.finditer(body):
        ent(m.group(1), "Regulation")
        rel(company, "SUBJECT_TO", m.group(1), m.start())
    for m in _STAKE.finditer(body):
        name = m.group(2).strip()
        if name and name.split()[0] not in {"The", "In", "Of", "We", "Our"}:
            ent(name, "JointVenture")
            rel(company, "HOLDS_STAKE_IN", name, m.start())
    return PassageFacts(entities=list(entities.values()), relations=relations)


class _Messages:
    async def parse(self, *, model, max_tokens, system, messages, output_format, output_config):  # noqa: ARG002
        user = messages[0]["content"]
        if output_format is not PassageFacts:
            raise TypeError(f"stand-in model only answers PassageFacts, not {output_format.__name__}")
        reply = stand_in_reply(user)
        out_chars = len(reply.model_dump_json())
        in_chars = len(system) + len(user) + len(json.dumps(output_format.model_json_schema()))
        stop = "refusal" if REFUSE_MARKER in user else "max_tokens" if FAIL_MARKER in user else "end_turn"
        return SimpleNamespace(
            parsed_output=reply,
            stop_reason=stop,
            stop_details="stand-in refusal" if stop == "refusal" else None,
            usage=SimpleNamespace(input_tokens=in_chars // 4 + 1, output_tokens=out_chars // 4 + 1),
        )


class StandInAnthropic:
    def __init__(self, *args, **kwargs) -> None:  # noqa: ARG002
        self.messages = _Messages()


def stand_in_client(cache_dir: str | Path, **kwargs) -> llm_module.CachedAnthropic:
    """A CachedAnthropic whose SDK client is the stand-in. The real SDK client is never built."""
    with mock.patch.object(llm_module.anthropic, "AsyncAnthropic", StandInAnthropic):
        return llm_module.CachedAnthropic(STAND_IN_MODEL, cache_dir, **kwargs)
