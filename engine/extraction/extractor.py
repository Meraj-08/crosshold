"""One model call per passage piece: concepts and their relations, turned into SelfGraph facts.

The model sees only the piece's header and prose (prepare.Piece.extraction_input) and returns
`PassageFacts`. Everything after that is deterministic code:

- Our eight companies are mapped to their canonical spine names, so mentions join the spine.
- A segment name gets the filing company's name in front when the model left it out.
- A relation whose endpoints are not entities of this piece, or whose endpoint types the schema
  does not allow, is dropped and counted.
- A quote is kept as evidence only if it occurs in the original prose after OCR normalization.
- Passage -MENTIONS-> every extracted entity except the filing's own company.

`PassageExtractor` also implements SelfGraph's Extractor protocol (`extract(document)`), so it
can be passed as `SelfGraph(extractor=...)`; the pilot calls `extract_piece` directly so that
model calls run concurrently and graph writes run in order.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field
from selfgraph import entity_id
from selfgraph.models import Extraction, ParsedDocument
from selfgraph.protocols import LLMClient

from engine.extraction.evidence import EvidenceText
from engine.extraction.llm import Refused
from engine.extraction.prepare import Piece
from engine.ontology.schema import (
    CONCEPT_RELATION_TYPES,
    CONCEPT_RELATIONS,
    CONCEPT_TYPES,
    canonical_company,
    company_aliases,
    company_name,
    passage_entity_id,
)

PROMPT_VERSION = "crosshold-extract-v2"

ConceptType = Literal[tuple(CONCEPT_TYPES)]  # type: ignore[valid-type]
ConceptRelation = Literal[CONCEPT_RELATION_TYPES]  # type: ignore[valid-type]


class ExtractedEntity(BaseModel):
    name: str = Field(description="Canonical name, as short as the text allows")
    type: ConceptType


class ExtractedRelation(BaseModel):
    source: str = Field(description="Name of an entity in `entities`, or the filing company")
    relation: ConceptRelation
    target: str = Field(description="Name of an entity in `entities`")
    quote: str = Field(description="Verbatim span of the passage that states this, at most 30 words")


class PassageFacts(BaseModel):
    entities: list[ExtractedEntity] = Field(default_factory=list)
    relations: list[ExtractedRelation] = Field(default_factory=list)


def _catalog() -> str:
    types = "\n".join(f"- {name}: {desc}" for name, desc in CONCEPT_TYPES.items())
    rels = "\n".join(
        f"- {t} ({'/'.join(f)} -> {'/'.join(to)}): {d}" for t, f, to, d in CONCEPT_RELATIONS
    )
    return f"Entity types:\n{types}\n\nRelation types:\n{rels}"


SYSTEM_PROMPT = f"""You build a knowledge graph from passages of companies' annual reports (Form 10-K).
Extract the concepts a passage names and the relations it states between them.

{_catalog()}

Rules:
- Extract only what the passage states. Do not use outside knowledge.
- Use only the entity and relation types above. Skip anything that fits none of them.
- Names, not values: amounts, percentages and dates are never entities. Name metrics and risks
  generically ("Capital expenditures", "Commodity price volatility") so they match across companies.
- Name a segment with its company in front ("Chevron Downstream").
- Refer to the filing company by the exact name given in the message. Other companies keep the name
  the passage uses.
- Every relation needs a quote: a short verbatim span of the passage (at most 30 words) that states it.
- For REPORTS_METRIC quote the full statement, including exclusions, adjustments, amounts and
  the periods they apply to, even if longer than 30 words. Never infer periods from the header.
- A passage may state nothing extractable; then return empty lists."""


def user_prompt(piece: Piece) -> str:
    return (
        f"Filing company: {company_name(piece.company)} (ticker {piece.company}).\n\n"
        f'Passage:\n"""\n{piece.extraction_input}\n"""'
    )


_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()


_ALLOWED = {t: (set(f), set(to)) for t, f, to, _ in CONCEPT_RELATIONS}


@dataclass
class PieceResult:
    piece_id: str
    passage_id: str
    status: str  # extracted | no_prose | refused | failed | budget
    facts: dict = field(default_factory=lambda: {"entities": [], "relations": []})
    error: str | None = None
    seconds: float = 0.0
    stats: dict = field(default_factory=dict)


def to_facts(piece: Piece, out: PassageFacts) -> tuple[dict, dict]:
    """Deterministic conversion of the model's reply into SelfGraph facts, with counts."""
    own = company_name(piece.company)
    own_names = [own, *company_aliases(piece.company)]
    stats = {
        "entities_returned": len(out.entities),
        "relations_returned": len(out.relations),
        "entities_dropped": 0,
        "relations_unresolved": 0,
        "relations_off_schema": 0,
        "relations_merged": 0,
        "quotes_verified": 0,
        "quotes_unverified": 0,
    }
    entities: dict[str, dict] = {}
    lookup: dict[str, tuple[str, str]] = {}  # normalized name -> (id, type)

    def add(type_: str, name: str) -> str:
        eid = entity_id(type_, name)
        entities.setdefault(eid, {"type": type_, "name": name})
        return eid

    for ent in out.entities:
        name = " ".join(ent.name.split())
        if not name or not re.search(r"[A-Za-z]", name) or len(name.split()) > 12:
            stats["entities_dropped"] += 1
            continue
        type_ = ent.type
        if type_ == "Company":
            name = canonical_company(name) or name
        elif type_ == "Segment" and not any(
            re.search(rf"\b{re.escape(n)}\b", name, re.IGNORECASE) for n in own_names
        ):
            name = f"{own} {name}"
        try:
            eid = add(type_, name)
        except Exception:  # noqa: BLE001 - SelfGraph rejects some names; count and move on
            stats["entities_dropped"] += 1
            continue
        lookup.setdefault(_norm(ent.name), (eid, type_))
        lookup.setdefault(_norm(name), (eid, type_))

    def resolve(name: str) -> tuple[str, str] | None:
        hit = lookup.get(_norm(name))
        if hit:
            return hit
        canon = canonical_company(name)
        if canon is not None:
            return add("Company", canon), "Company"
        return None

    prose = EvidenceText(piece.text)
    relations: dict[tuple[str, str, str], dict] = {}
    for rel in out.relations:
        src, dst = resolve(rel.source), resolve(rel.target)
        if src is None or dst is None or src[0] == dst[0]:
            stats["relations_unresolved"] += 1
            continue
        froms, tos = _ALLOWED[rel.relation]
        if src[1] not in froms or dst[1] not in tos:
            stats["relations_off_schema"] += 1
            reason = f"off_schema:{src[1]}:{rel.relation}:{dst[1]}"
            stats[reason] = stats.get(reason, 0) + 1
            continue
        evidence = {"source_id": piece.piece_id}
        quote = prose.match(rel.quote, metric=rel.relation == "REPORTS_METRIC")
        if quote:
            evidence["quote"] = quote
            stats["quotes_verified"] += 1
        else:
            stats["quotes_unverified"] += 1
        key = (src[0], rel.relation, dst[0])
        if key in relations:
            stats["relations_merged"] += 1
        row = relations.setdefault(
            key, {"from_entity": src[0], "type": rel.relation, "to_entity": dst[0], "evidence": []}
        )
        if evidence not in row["evidence"]:
            row["evidence"].append(evidence)

    passage = passage_entity_id(piece.passage_id)
    own_id = entity_id("Company", own)
    for eid in list(entities):
        if eid == own_id:
            continue
        relations.setdefault(
            (passage, "MENTIONS", eid),
            {"from_entity": passage, "type": "MENTIONS", "to_entity": eid, "evidence": [{"source_id": piece.piece_id}]},
        )
    stats["entities"] = len(entities)
    stats["relations"] = sum(1 for k in relations if k[1] != "MENTIONS")
    stats["mentions"] = sum(1 for k in relations if k[1] == "MENTIONS")
    return {"entities": list(entities.values()), "relations": list(relations.values())}, stats


class BudgetStop(Exception):
    """Raised by a budgeted client when the next call could exceed the spending cap."""


class PassageExtractor:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def extract_piece(self, piece: Piece) -> PieceResult:
        result = PieceResult(piece.piece_id, piece.passage_id, "no_prose")
        if not piece.needs_extraction:
            return result
        started = time.monotonic()
        try:
            out = await self.llm.generate(system=SYSTEM_PROMPT, user=user_prompt(piece), output=PassageFacts)
            result.facts, result.stats = to_facts(piece, out)
            result.status = "extracted"
        except BudgetStop as exc:
            result.status, result.error = "budget", str(exc)
        except Refused as exc:
            result.status, result.error = "refused", str(exc)
        except Exception as exc:  # noqa: BLE001 - one bad piece must not stop the pilot
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        result.seconds = round(time.monotonic() - started, 3)
        return result

    async def extract(self, document: ParsedDocument) -> Extraction:
        """SelfGraph Extractor protocol. Needs the piece metadata the pilot stores with each source."""
        m = document.metadata
        _, _, text = document.text.partition("\n")
        piece = Piece(
            passage_id=str(m["passage_id"]),
            piece=int(m["piece"]),
            pieces=int(m["pieces"]),
            company=str(m["company"]),
            fiscal_year=m.get("fiscal_year"),
            filing_type=m.get("filing_type"),
            start=int(m.get("start", 0)),
            end=int(m.get("end", len(text))),
            text=text,
        )
        result = await self.extract_piece(piece)
        if result.status in ("failed", "refused", "budget"):
            raise RuntimeError(f"{piece.piece_id}: {result.status}: {result.error}")
        return Extraction.model_validate(result.facts)
