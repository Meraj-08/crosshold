import asyncio
import json

import pytest

from engine.extraction import llm as llm_module
from engine.extraction.budget import BudgetedClient, usage_rows
from engine.extraction.extractor import (
    ExtractedEntity as E,
    ExtractedRelation as R,
    PassageExtractor,
    PassageFacts,
    to_facts,
)
from engine.extraction.prepare import split_passage
from engine.extraction.standin import FAIL_MARKER, REFUSE_MARKER, stand_in_client

PROSE = (
    "Chevron holds a 50 percent interest in Chevron Phillips Chemical, which operates plants in Texas. "
    "Capital expenditures rose in the Upstream segment. The company is exposed to climate change risk "
    "under the Inflation Reduction Act, and also partners with Exxon Mobil Corporation in Kazakhstan."
)


def passage(pid, text, company="CVX", fy=2023):
    return {"passage_id": pid, "dataset": "finmultihopqa", "company": company, "fiscal_year": fy,
            "filing_type": "10-K", "filing_date": None, "section": None, "text": text, "source_url": None}


@pytest.fixture(autouse=True)
def no_real_sdk(monkeypatch):
    """Building the real Anthropic client anywhere in these tests is a failure."""
    def refuse(*a, **k):
        raise AssertionError("real Anthropic client constructed")
    monkeypatch.setattr(llm_module.anthropic, "AsyncAnthropic", refuse)


def piece(text=PROSE, company="CVX"):
    return split_passage(passage("CVX_10k_2023.pdf|page_1|chunk_1", text, company))[0]


def test_to_facts_canonicalizes_checks_and_links():
    out = PassageFacts(
        entities=[
            E(name="Chevron Corporation", type="Company"),
            E(name="Chevron Phillips Chemical", type="JointVenture"),
            E(name="Upstream", type="Segment"),
            E(name="Capital expenditures", type="FinancialMetric"),
            E(name="Exxon Mobil Corporation", type="Company"),
            E(name="Texas", type="Place"),
            E(name="12345", type="Place"),
        ],
        relations=[
            R(source="Chevron", relation="HOLDS_STAKE_IN", target="Chevron Phillips Chemical",
              quote="holds a 50 percent   interest in Chevron Phillips Chemical"),
            R(source="Upstream", relation="REPORTS_METRIC", target="Capital expenditures", quote="not in the text"),
            R(source="Chevron", relation="HAS_SEGMENT", target="Nowhere", quote="x"),
            R(source="Texas", relation="HAS_SEGMENT", target="Upstream", quote="x"),
        ],
    )
    facts, stats = to_facts(piece(), out)
    ids = {e["name"]: e for e in facts["entities"]}
    assert "Chevron" in ids and "Chevron Corporation" not in ids  # mapped to the spine name
    assert "ExxonMobil" in ids
    assert "Chevron Upstream" in ids  # segment gets its company
    assert "12345" not in ids
    rels = {(r["from_entity"], r["type"], r["to_entity"]): r for r in facts["relations"]}
    stake = rels[("company:chevron", "HOLDS_STAKE_IN", "jointventure:chevron-phillips-chemical")]
    assert stake["evidence"] == [{"source_id": "CVX_10k_2023.pdf|page_1|chunk_1#0",
                                  "quote": "holds a 50 percent interest in Chevron Phillips Chemical"}]
    metric = rels[("segment:chevron-upstream", "REPORTS_METRIC", "financialmetric:capital-expenditures")]
    assert "quote" not in metric["evidence"][0]
    assert stats["relations_unresolved"] == 1 and stats["relations_off_schema"] == 1
    assert stats["quotes_verified"] == 1 and stats["quotes_unverified"] == 1
    mentions = {r[2] for r in rels if r[1] == "MENTIONS"}
    assert "company:chevron" not in mentions  # no hub on the filing's own company
    assert "company:exxonmobil" in mentions and "place:texas" in mentions
    assert all(r[0] == "passage:cvx_10k_2023-pdf-page_1-chunk_1" for r in rels if r[1] == "MENTIONS")


def test_segment_prefix_uses_whole_words():
    keep = PassageFacts(entities=[E(name="Southern Company Gas", type="Segment")])
    assert to_facts(piece(company="SO"), keep)[0]["entities"][0]["name"] == "Southern Company Gas"
    # "SO" is a ticker alias; it must not count as present inside "Social".
    add = PassageFacts(entities=[E(name="Social Media", type="Segment")])
    assert to_facts(piece(company="SO"), add)[0]["entities"][0]["name"] == "Southern Company Social Media"


def test_refusal_and_cut_off_are_recorded(tmp_path):
    client = BudgetedClient(stand_in_client(tmp_path), 10, price_as="claude-haiku-5-5")
    ex = PassageExtractor(client)
    ok = asyncio.run(ex.extract_piece(piece()))
    refused = asyncio.run(ex.extract_piece(piece(PROSE + " " + REFUSE_MARKER)))
    cut = asyncio.run(ex.extract_piece(piece(PROSE + " " + FAIL_MARKER)))
    skipped = asyncio.run(ex.extract_piece(piece("| a | b |\n" * 30)))
    assert [ok.status, refused.status, cut.status, skipped.status] == ["extracted", "refused", "failed", "no_prose"]
    assert "max_tokens" in cut.error
    rows = usage_rows(client.inner.usage_log)
    assert len(rows) == 3 and all(not row["cached"] for row in rows)
    assert client.spent() == pytest.approx(sum(client.cost(r["input_tokens"], r["output_tokens"]) for r in rows))
    assert len(list(tmp_path.glob("*/*.json"))) == 1


def test_unknown_usage_stops_queued_and_future_requests(tmp_path, monkeypatch):
    from unittest.mock import Mock

    async def timeout(**kwargs):
        await asyncio.sleep(0)
        raise TimeoutError("unknown usage")

    sdk = Mock()
    sdk.return_value.messages.parse = Mock(side_effect=timeout)
    monkeypatch.setattr(llm_module.anthropic, "AsyncAnthropic", sdk)
    inner = llm_module.CachedAnthropic("claude-sonnet-5-5", tmp_path, concurrency=1)
    sdk.assert_called_once_with(max_retries=0)
    client = BudgetedClient(inner, 2)
    ex = PassageExtractor(client)

    async def run():
        return await asyncio.gather(*(ex.extract_piece(piece(PROSE + str(i))) for i in range(2)))

    first, queued = asyncio.run(run())
    assert "TimeoutError" in first.error
    assert queued.status in ("failed", "budget")
    assert client.stopped and client.spent() == 0
    assert asyncio.run(ex.extract_piece(piece())).status == "budget"
    sdk.return_value.messages.parse.assert_called_once()


def test_cache_makes_rerun_free_and_cap_stops_before_exceeding(tmp_path):
    p = piece()
    first = BudgetedClient(stand_in_client(tmp_path), 10, price_as="claude-sonnet-5-5")
    asyncio.run(PassageExtractor(first).extract_piece(p))
    assert first.spent() > 0
    again = BudgetedClient(stand_in_client(tmp_path), 0.0, price_as="claude-sonnet-5-5")
    assert asyncio.run(PassageExtractor(again).extract_piece(p)).status == "extracted"  # cached: free even at $0
    assert again.spent() == 0
    other = piece(PROSE + " Different text so the cache misses.")
    tiny = BudgetedClient(stand_in_client(tmp_path), 0.001, price_as="claude-sonnet-5-5")
    assert asyncio.run(PassageExtractor(tiny).extract_piece(other)).status == "budget"
    assert tiny.stopped and tiny.spent() == 0


def test_byte_reservation_includes_schema_and_output(tmp_path):
    client = BudgetedClient(stand_in_client(tmp_path, max_tokens=6000), 2, price_as="claude-sonnet-5-5")
    schema = json.dumps(PassageFacts.model_json_schema())
    required = client.cost(len(("£€" + schema).encode()) + 1000, 6000)
    assert client.worst_case("£", "€", PassageFacts) == required


def test_log_failure_stops_requests(tmp_path, monkeypatch):
    client = BudgetedClient(stand_in_client(tmp_path), 2, price_as="claude-sonnet-5-5")

    async def fail(*args, **kwargs):
        raise OSError("cannot record usage")

    monkeypatch.setattr(client.inner, "_record", fail)
    extractor = PassageExtractor(client)
    assert asyncio.run(extractor.extract_piece(piece())).status == "failed"
    assert client.stopped and client.inner._usage_unknown
    assert asyncio.run(extractor.extract_piece(piece())).status == "budget"


def test_cap_holds_under_concurrency(tmp_path):
    texts = [PROSE + f" Variant {i}." for i in range(20)]
    # The output reservation alone exceeds half the cap at this client's default limit.
    client = BudgetedClient(stand_in_client(tmp_path), 0.12, price_as="claude-sonnet-5-5")
    ex = PassageExtractor(client)

    async def go():
        return await asyncio.gather(*(ex.extract_piece(piece(t)) for t in texts))

    results = asyncio.run(go())
    statuses = [r.status for r in results]
    assert "budget" in statuses and "extracted" in statuses
    assert client.spent() <= 0.12


def test_selfgraph_extractor_protocol(tmp_path):
    """The extractor also plugs into SelfGraph(extractor=...) and gets the piece from source metadata."""
    pytest.importorskip("kuzu")
    from selfgraph import SelfGraph

    from engine.extraction.pilot import piece_metadata
    from engine.extraction.spine import build_spine
    from engine.extraction.store import open_store
    from engine.ontology.schema import SCHEMA

    row = passage("CVX_10k_2023.pdf|page_1|chunk_1", PROSE)
    p = split_passage(row)[0]
    ex = PassageExtractor(BudgetedClient(stand_in_client(tmp_path), 1, price_as="claude-haiku-5-5"))

    async def go():
        async with SelfGraph(store=open_store("memory", "finmultihopqa"), namespace="finmultihopqa",
                             schema=SCHEMA, extractor=ex) as g:
            await g.insert.facts(build_spine([row], "finmultihopqa"))
            res = await g.insert.text(p.indexed_text, source_id=p.piece_id,
                                      metadata=piece_metadata(p, "finmultihopqa"))
            return {r.type for r in res.relations}

    assert {"MENTIONS", "HOLDS_STAKE_IN"} <= asyncio.run(go())


def test_pilot_end_to_end(tmp_path, capsys):
    pytest.importorskip("kuzu")
    from engine.extraction import pilot

    rows = [
        passage("CVX_10k_2023.pdf|page_1|chunk_1", PROSE),
        passage("CVX_10k_2024.pdf|page_2|chunk_1", PROSE.replace("rose", "fell"), fy=2024),
        passage("XOM_10k_2023.pdf|page_3|chunk_1", "ExxonMobil reports net income and faces climate change risk "
                "in Kazakhstan and Texas under the Inflation Reduction Act. " * 3, company="XOM"),
        passage("XOM_10k_2023.pdf|page_4|chunk_1", "|  a  |  b  |\n" * 40, company="XOM"),
        passage("DIS_10k_2023.pdf|page_5|chunk_1", ("Disney earnings and revenues in Florida. " * 40 + "\n\n") * 6,
                company="DIS"),
        passage("DIS_10k_2023.pdf|page_6|chunk_1", PROSE + " " + REFUSE_MARKER, company="DIS"),
    ]
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text("".join(json.dumps(r) + "\n" for r in rows))
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps([r["passage_id"] for r in rows]))
    argv = ["--ids", str(ids), "--corpus", str(corpus), "--max-usd", "1", "--stand-in", "--store", "memory",
            "--cache-dir", str(tmp_path / "cache"), "--out", str(tmp_path / "out")]

    assert pilot.main(argv) == pilot.EXIT_INCOMPLETE  # one refusal: reports written, run incomplete
    rep = json.loads((tmp_path / "out" / "report.json").read_text())
    assert rep["passages"]["requested"] == 6 and rep["passages"]["attempted"] == 6
    assert (rep["mode"], rep["transport"]) == ("stand-in", "stand-in")
    c = rep["completion"]
    assert c["extraction_complete"] is False and c["pieces_refused"] == 1 and c["pieces_no_prose"] == 1
    assert c["passages_incomplete"] == ["DIS_10k_2023.pdf|page_6|chunk_1"] and c["passages_complete"] == 5
    assert "INCOMPLETE" in (tmp_path / "out" / "report.md").read_text()
    assert rep["passages"]["split_passages"] == 1
    assert rep["pieces_by_status"]["no_prose"] == 1 and rep["pieces_by_status"]["refused"] == 1
    assert [f["status"] for f in rep["failures"]] == ["refused"]
    nodes = rep["graph_namespace_totals"]["nodes_by_type"]
    assert nodes["Passage"] == 6 and nodes["FiscalYear"] == 2 and nodes["Filing"] == 4
    edges = rep["graph_namespace_totals"]["edges_by_type"]
    assert edges["CONTAINS"] == 6 and edges["MENTIONS"] > 0 and edges["HOLDS_STAKE_IN"] >= 1
    assert any(p["kind"] == "cross-company" for p in rep["evidence_paths"])
    assert any(p["kind"] == "cross-year" for p in rep["evidence_paths"])
    u = rep["usage"]
    assert u["simulated_calls"] > 0 and u["simulated_cost_usd"] > 0
    assert u["real_calls"] == 0 and u["real_spend_usd"] == 0.0
    assert rep["projection_full_corpus"]["kind"] == "estimate"
    assert set(rep["projection_full_corpus"]["cost_usd_by_model"]) == set(llm_module.PRICES)

    assert pilot.main(argv[:-2] + ["--out", str(tmp_path / "out2")]) == pilot.EXIT_INCOMPLETE  # refusal again
    rerun = json.loads((tmp_path / "out2" / "report.json").read_text())
    assert rerun["usage"]["simulated_calls"] == 1 and rerun["usage"]["real_spend_usd"] == 0
    assert rerun["graph_namespace_totals"] == rep["graph_namespace_totals"]


def test_pilot_refuses_without_mode_flag_and_gold_inputs(tmp_path):
    from engine.extraction import pilot

    with pytest.raises(SystemExit):
        pilot.parse_args(["--ids", "x.json", "--max-usd", "1"])
    with pytest.raises(SystemExit):
        pilot.parse_args(["--ids", "frozen/gold_passages.json", "--max-usd", "1", "--stand-in"])
    with pytest.raises(SystemExit):
        pilot.parse_args(["--ids", "x.json", "--max-usd", "1", "--stand-in", "--real-api"])
    offline = ["--ids", "sample.json", "--max-usd", "1", "--stand-in"]
    assert pilot.parse_args(offline).store == "memory"
    with pytest.raises(SystemExit):
        pilot.parse_args(offline + ["--store", "hydradb"])
    assert pilot.parse_args(offline + ["--store", "hydradb", "--namespace", "dryrun-test"]).store == "hydradb"


def test_dryrun_namespace_guard_and_drop():
    from engine.extraction.store import drop_dryrun_namespace, open_graph

    async def go():
        async with open_graph("memory", "finmultihopqa", "dryrun-test") as g:
            await g.insert.facts({"entities": [{"type": "Place", "name": "Texas"}]})
            for bad in ("finmultihopqa", "dryrun-", "dryrun-x' OR 1=1", "finrate"):
                with pytest.raises(ValueError):
                    await drop_dryrun_namespace(g, bad)
            assert await drop_dryrun_namespace(g, "dryrun-test") >= 1
            return await g.entities.list()

    assert asyncio.run(go()).items == []


def _small_pilot(tmp_path, rows):
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text("".join(json.dumps(r) + "\n" for r in rows))
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps([r["passage_id"] for r in rows]))
    return ["--ids", str(ids), "--corpus", str(corpus), "--stand-in", "--store", "memory",
            "--cache-dir", str(tmp_path / "cache")]


def test_pilot_completion_and_exit_codes(tmp_path):
    pytest.importorskip("kuzu")
    from engine.extraction import pilot

    rows = [
        passage("CVX_10k_2023.pdf|page_1|chunk_1", PROSE),
        passage("XOM_10k_2023.pdf|page_2|chunk_1", "ExxonMobil reports net income in Texas. " * 10, company="XOM"),
        passage("XOM_10k_2023.pdf|page_3|chunk_1", "|  a  |  b  |\n" * 40, company="XOM"),
    ]
    base = _small_pilot(tmp_path, rows)
    report = lambda name: json.loads((tmp_path / name / "report.json").read_text())  # noqa: E731

    # Cold run at $0: every model call is blocked, reports are still written, exit is non-zero.
    assert pilot.main(base + ["--max-usd", "0", "--out", str(tmp_path / "cold")]) == pilot.EXIT_INCOMPLETE
    cold = report("cold")
    assert cold["stopped_by_cap"] is True and cold["completion"]["extraction_complete"] is False
    assert cold["completion"]["pieces_budget"] == 2 and cold["completion"]["pieces_no_prose"] == 1
    assert cold["passages"]["attempted"] == 1  # only the table-only passage
    assert cold["usage"]["simulated_calls"] == 0 and cold["usage"]["real_spend_usd"] == 0.0

    # Complete run: exit 0, simulated cost separated from real spend.
    assert pilot.main(base + ["--max-usd", "1", "--out", str(tmp_path / "full")]) == 0
    full = report("full")
    assert full["completion"]["extraction_complete"] is True and full["completion"]["passages_incomplete"] == []
    assert full["usage"]["simulated_calls"] == 2 and full["usage"]["real_calls"] == 0
    md = (tmp_path / "full" / "report.md").read_text()
    assert "real spend $0.0000" in md and "(not spent)" in md and "ESTIMATE" in md

    # Fully cached replay at $0: complete and successful.
    assert pilot.main(base + ["--max-usd", "0", "--out", str(tmp_path / "replay")]) == 0
    replay = report("replay")
    assert replay["completion"]["extraction_complete"] is True and replay["stopped_by_cap"] is False
    assert replay["usage"]["cached_calls"] == 2 and replay["usage"]["simulated_calls"] == 0


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_invalid_cap_is_rejected_before_client_creation(value):
    from engine.extraction.pilot import parse_args

    with pytest.raises(SystemExit):
        parse_args(["--stand-in", "--ids", "sample", "--max-usd", value])


def test_segment_facts_survive_without_retyping_companies():
    text = "NEER owns approximately 70% of Duane A rnold. NEER faces risk and NRC rules."
    obj = PassageFacts(
        entities=[E(name="NEER", type="Segment"), E(name="Duane Arnold", type="JointVenture"),
                  E(name="NRC rules", type="Regulation"), E(name="risk", type="Risk"),
                  E(name="Other Corp", type="Company")],
        relations=[R(source="NEER", relation="HOLDS_STAKE_IN", target="Duane Arnold",
                     quote="NEER owns approximately 70% of Duane Arnold."),
                   R(source="NEER", relation="SUBJECT_TO", target="NRC rules", quote="NRC rules"),
                   R(source="NEER", relation="EXPOSED_TO", target="risk", quote="faces risk"),
                   R(source="NextEra Energy", relation="HAS_SEGMENT", target="Other Corp", quote="NEER")])
    facts, stats = to_facts(piece(text, "NEE"), obj)
    assert stats["relations"] == stats["quotes_verified"] == 3
    assert stats["off_schema:Company:HAS_SEGMENT:Company"] == stats["relations_off_schema"] == 1
    stake = next(r for r in facts["relations"] if r["type"] == "HOLDS_STAKE_IN")
    assert stake["from_entity"].startswith("segment:")
    assert stake["to_entity"] == "jointventure:duane-arnold"
    assert "Duane A rnold" in stake["evidence"][0]["quote"]


def test_ocr_citations_are_original_spans():
    from engine.extraction.evidence import EvidenceText

    text = "Duke E nergy, through its G U &amp;I segm ent, has a 7.5% equity ownership interest in Sabal T rail."
    assert EvidenceText(text).match(
        "Duke Energy, through its GU&I segment, has a 7.5% equity ownership interest in Sabal Trail."
    ) == text
    raw = "The ﬁrm’s non‑cash  adjust-\nment for Café."
    assert EvidenceText(raw).match("The firm's noncash adjustment for Cafe\u0301.") == raw
    assert EvidenceText(text).match("a 75% equity ownership interest") is None
    assert EvidenceText(text).match("a 7.6% equity ownership interest") is None
    assert EvidenceText(text).match("5% equity") is None
    assert EvidenceText(text).match("a 7") is None
    assert EvidenceText("12 34").match("1234") is None
    assert EvidenceText("decrease -7.5%").match("decrease 7.5%") is None
    assert EvidenceText("before\n| hidden |\nafter").match("before after") is None
    assert EvidenceText("before\n| hidden |\nafter").match("hidden") is None


def test_metric_evidence_keeps_qualifiers_by_source_and_counts_duplicates():
    statement = ("Amounts for Southern Company exclude regulatory assets of $173 million and $190 million "
                 "at December 31, 2023 and 2022, respectively, adjusted for pension costs.")
    second = "Adjusted regulatory assets were $4.5 million in 2021."
    rel = R(source="Southern Company", relation="REPORTS_METRIC", target="Regulatory assets",
            quote="exclude regulatory assets")
    out = PassageFacts(entities=[E(name=rel.target, type="FinancialMetric")],
                       relations=[rel, rel, rel.model_copy(update={"quote": "Adjusted regulatory assets"})])
    facts, stats = to_facts(piece("Intro. " + statement + " " + second + " Other items.", "SO"), out)
    metric = next(r for r in facts["relations"] if r["type"] == "REPORTS_METRIC")
    assert [e["quote"] for e in metric["evidence"]] == [statement, second]
    assert stats["relations_merged"] == 2
    assert stats["relations"] == 1
