import json
import random

import pytest

from engine.extraction.prepare import (
    MAX_PIECE_CHARS,
    effective_len,
    header,
    passage_of,
    prose_of,
    read_ids,
    split_offsets,
    split_passage,
)
from engine.extraction.spine import build_spine
from engine.ontology.schema import SCHEMA, canonical_company, company_id


def passage(pid="DIS_10k_2023.pdf|page_41|chunk_2", text="Some text.", company="DIS", fy=2023):
    return {"passage_id": pid, "dataset": "finmultihopqa", "company": company, "fiscal_year": fy,
            "filing_type": "10-K", "filing_date": None, "section": None, "text": text, "source_url": None}


def test_header_matches_contract():
    assert header("DIS", 2023, "10-K") == "[Company: DIS | Fiscal year: FY2023 | Form 10-K]"
    piece = split_passage(passage())[0]
    assert piece.indexed_text == "[Company: DIS | Fiscal year: FY2023 | Form 10-K]\nSome text."


def test_header_leaves_out_an_unknown_fiscal_year():
    assert header("VLO", None, "10-K") == "[Company: VLO | Form 10-K]"
    piece = split_passage({**passage(company="VLO", fy=None), "dataset": "finrate"})[0]
    assert piece.indexed_text == "[Company: VLO | Form 10-K]\nSome text."
    # The extraction prompt keeps the header the cached Fin-RATE extraction was keyed on.
    assert piece.extraction_input.startswith("[Company: VLO | Fiscal year: unknown | Form 10-K]\n")


def test_short_passage_is_one_piece_with_its_id():
    pieces = split_passage(passage())
    assert len(pieces) == 1 and pieces[0].piece_id == "DIS_10k_2023.pdf|page_41|chunk_2#0"
    assert passage_of(pieces[0].piece_id) == "DIS_10k_2023.pdf|page_41|chunk_2"


def test_long_passage_splits_on_paragraphs_and_rejoins_exactly():
    paras = [" ".join(f"word{i}_{j}" for j in range(150)) for i in range(12)]
    text = "\n\n".join(paras)
    pieces = split_passage(passage(text=text))
    assert len(pieces) > 1
    assert "".join(p.text for p in pieces) == text  # never edited
    assert all(effective_len(p.text) <= MAX_PIECE_CHARS for p in pieces)
    assert all(p.text.endswith("\n\n") for p in pieces[:-1])  # cut at paragraph breaks
    assert {p.passage_id for p in pieces} == {"DIS_10k_2023.pdf|page_41|chunk_2"}
    assert [p.piece for p in pieces] == list(range(len(pieces)))


def test_padded_table_is_measured_by_effective_length():
    row = "| Revenue" + " " * 400 + "| 100" + " " * 400 + "|\n"
    text = row * 200  # 160,000 raw characters, about 3,000 effective
    assert len(split_passage(passage(text=text))) == 1


def test_unbroken_text_is_hard_cut_and_rejoins():
    text = "x" * 20000
    bounds = split_offsets(text, 6000)
    assert "".join(text[s:e] for s, e in bounds) == text
    assert all(e - s <= 6000 for s, e in bounds)


def test_random_texts_always_rejoin():
    rng = random.Random(7)
    for _ in range(50):
        text = "".join(rng.choice(["a", "b ", "\n", "\n\n", "|  x  |\n", "    "]) for _ in range(rng.randint(0, 9000)))
        bounds = split_offsets(text, 500)
        assert "".join(text[s:e] for s, e in bounds) == text
        assert all(effective_len(text[s:e]) <= 500 for s, e in bounds)


def test_prose_drops_tables_and_keeps_text():
    text = "Intro line.\n|  a   |  b  |\n|---|---|\n|  1 |  2 |\nAfter   the    table."
    assert prose_of(text) == "Intro line.\nAfter the table."


def test_table_only_passage_needs_no_extraction():
    assert not split_passage(passage(text="| a | b |\n| 1 | 2 |\n" * 50))[0].needs_extraction


def test_hash_in_passage_id_is_rejected():
    with pytest.raises(ValueError):
        split_passage(passage(pid="bad#id"))


def test_read_ids_formats(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(["x|1", "y|2", "x|1"]))
    (tmp_path / "b.json").write_text(json.dumps({"passage_ids": ["x|1"]}))
    (tmp_path / "c.txt").write_text("# comment\nx|1\n\ny|2\n")
    assert read_ids(tmp_path / "a.json") == ["x|1", "y|2"]
    assert read_ids(tmp_path / "b.json") == ["x|1"]
    assert read_ids(tmp_path / "c.txt") == ["x|1", "y|2"]


def test_spine_is_deterministic_and_uses_no_text():
    rows = [passage(f"CVX_10k_{y}.pdf|page_{i}|chunk_1", text=None, company="CVX", fy=y)
            for y in (2022, 2023, 2024) for i in range(3)]
    rows.append(passage("ZZZ_10k_2023.pdf|page_1|chunk_1", text=None, company="ZZZ"))
    a = build_spine(rows, "finmultihopqa")
    b = build_spine(list(reversed(rows)), "finmultihopqa")
    assert a == b
    types = {e["type"] for e in a["entities"]}
    assert types == {"Sector", "Company", "FiscalYear", "Filing", "Passage"}
    years = sorted(e["name"] for e in a["entities"] if e["type"] == "FiscalYear")
    assert years == ["FY2022", "FY2023", "FY2024"]
    rels = {(r["from_entity"], r["type"], r["to_entity"]) for r in a["relations"]}
    assert ("fiscalyear:fy2022", "PRECEDES", "fiscalyear:fy2023") in rels
    assert ("fiscalyear:fy2023", "PRECEDES", "fiscalyear:fy2024") in rels
    assert (company_id("CVX"), "IN_SECTOR", "sector:energy") in rels
    # Unknown ticker: no sector guessed, named by ticker.
    assert not any(r[0] == "company:zzz" and r[1] == "IN_SECTOR" for r in rels)
    assert sum(1 for r in rels if r[1] == "CONTAINS") == 10


def test_spine_links_dated_filings_without_a_fiscal_year():
    """Fin-RATE gives a publication date and no fiscal period: Company -FILED-> Filing -CONTAINS-> Passage,
    named by date, with no FiscalYear node and no COVERS_YEAR edge."""
    def dated(pid, date, form="10-K", company="VLO"):
        return {**passage(pid, text=None, company=company, fy=None), "dataset": "finrate",
                "filing_type": form, "filing_date": date}
    rows = [dated("doc_1", "2025-02-26"), dated("doc_2", "2025-02-26"), dated("doc_3", "2024-02-22"),
            dated("doc_4", "2025-03-20", form="DEF"), dated("doc_5", None)]
    facts = build_spine(rows, "finrate")
    assert facts == build_spine(list(reversed(rows)), "finrate")
    filings = sorted(e["name"] for e in facts["entities"] if e["type"] == "Filing")
    assert filings == ["VLO 10-K filed 2024-02-22", "VLO 10-K filed 2025-02-26", "VLO DEF filed 2025-03-20"]
    assert not any(e["type"] == "FiscalYear" for e in facts["entities"])
    rels = {(r["from_entity"], r["type"], r["to_entity"]) for r in facts["relations"]}
    assert sum(1 for r in rels if r[1] == "FILED") == 3
    assert sum(1 for r in rels if r[1] == "CONTAINS") == 4  # doc_5 has neither year nor date: id only
    assert not any(r[1] == "COVERS_YEAR" for r in rels)
    filing = next(e for e in facts["entities"] if e["name"] == "VLO 10-K filed 2025-02-26")
    assert filing["properties"]["fiscal_year"] is None and filing["properties"]["filing_date"] == "2025-02-26"


def test_schema_and_company_names():
    assert {e.name for e in SCHEMA.entities} >= {"Sector", "Company", "FiscalYear", "Filing", "Passage", "Risk"}
    assert canonical_company("Exxon Mobil Corporation") == "ExxonMobil"
    assert canonical_company("The Walt Disney Company") == "Disney"
    assert canonical_company("Duke Energy Florida") is None
