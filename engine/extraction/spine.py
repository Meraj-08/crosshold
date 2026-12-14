"""Deterministic spine: Sector, Company, FiscalYear, Filing and Passage from corpus metadata only.

No model call, no passage text. The same passages always give the same facts, in the same order.
"""
from __future__ import annotations

from collections.abc import Iterable

from selfgraph import entity_id

from engine.ontology.schema import (
    company_aliases,
    company_name,
    filing_name,
    fiscal_year_name,
    sector_of,
)


def build_spine(passages: Iterable[dict], dataset: str) -> dict:
    """Facts for SelfGraph's insert.facts: {"entities": [...], "relations": [...]}."""
    entities: dict[str, dict] = {}
    relations: dict[tuple[str, str, str], dict] = {}

    def entity(type_: str, name: str, **extra) -> str:
        eid = entity_id(type_, name)
        entities.setdefault(eid, {"type": type_, "name": name, **extra})
        return eid

    def relation(src: str, rtype: str, dst: str) -> None:
        relations.setdefault((src, rtype, dst), {"from_entity": src, "type": rtype, "to_entity": dst})

    years: set[int] = set()
    for p in sorted(passages, key=lambda p: p["passage_id"]):
        ticker, fy, form = p["company"], p.get("fiscal_year"), p.get("filing_type") or "10-K"
        company = entity(
            "Company",
            company_name(ticker),
            aliases=company_aliases(ticker),
            external_ids={"ticker": ticker},
            properties={"ticker": ticker},
        )
        sector = sector_of(ticker)
        if sector is not None:
            relation(company, "IN_SECTOR", entity("Sector", sector))
        passage = entity(
            "Passage",
            p["passage_id"],
            external_ids={dataset: p["passage_id"]},
            properties={
                "passage_id": p["passage_id"],
                "dataset": dataset,
                "company": ticker,
                "fiscal_year": fy,
                "filing_type": form,
                "section": p.get("section"),
            },
        )
        filed = p.get("filing_date")
        if fy is None:
            # No fiscal period (Fin-RATE gives only the publication date). The filing is named and linked by
            # its date; no FiscalYear node, because a publication year is never used as a fiscal period.
            if not filed:
                continue  # neither year nor date: the passage stays reachable from its id only
            filing = entity(
                "Filing",
                filing_name(ticker, None, form, filing_date=filed),
                properties={"company": ticker, "fiscal_year": None, "form": form, "filing_date": filed},
            )
            relation(company, "FILED", filing)
            relation(filing, "CONTAINS", passage)
            continue
        years.add(int(fy))
        year = entity("FiscalYear", fiscal_year_name(fy), properties={"label": int(fy)})
        filing = entity(
            "Filing",
            filing_name(ticker, fy, form),
            properties={"company": ticker, "fiscal_year": int(fy), "form": form, "filing_date": filed},
        )
        relation(company, "FILED", filing)
        relation(filing, "COVERS_YEAR", year)
        relation(filing, "CONTAINS", passage)

    ordered = sorted(years)
    for a, b in zip(ordered, ordered[1:]):
        if b == a + 1:
            relation(entity_id("FiscalYear", fiscal_year_name(a)), "PRECEDES", entity_id("FiscalYear", fiscal_year_name(b)))

    return {"entities": list(entities.values()), "relations": list(relations.values())}
