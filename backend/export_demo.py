"""Rebuild the public snapshot without copying corpus text or raw scorer files."""
import json
import sys
from pathlib import Path

from .demo import BUNDLE, DATASET, check_public

CASES = [
    ("pascagoula", "How does Southern Company supply Chevron at Pascagoula?",
     "Southern’s Mississippi Power supplies electricity to Chevron’s Pascagoula refinery through at least 2038.",
     ["Southern / Mississippi Power", "supplies electricity to", "Pascagoula refinery", "operated by", "Chevron"],
     [("SO", "212|chunk_1", "Mississippi Power names Chevron as its largest retail customer and describes service through at least 2038."),
      ("CVX", "18|chunk_1", "Chevron identifies its Pascagoula refinery in its Gulf Coast operations.")]),
    ("alba", "What links ConocoPhillips and Chevron in the Alba venture?",
     "ConocoPhillips operates the Alba Unit offshore Equatorial Guinea. Chevron reports a 32% nonoperating interest in the Alba field.",
     ["ConocoPhillips", "operates", "Alba", "32% nonoperating field interest held by", "Chevron"],
     [("COP", "12|chunk_5", "ConocoPhillips operates the Alba and Block D contracts that form the unit."),
      ("CVX", "14|chunk_1", "Chevron reports a 32% stake in the gas and condensate field.")]),
    ("stabroek", "How did Hess connect Chevron and ExxonMobil at Stabroek in 2024?",
     "Chevron’s proposed acquisition of Hess faced arbitration over existing partners’ purchase rights on Guyana’s Stabroek Block, where ExxonMobil was developing oil projects.",
     ["Chevron / Hess deal", "subject to rights dispute at", "Stabroek", "developed by", "ExxonMobil"],
     [("CVX", "104|chunk_3", "Chevron discusses arbitration over a right of first refusal in the Hess Guyana agreement."),
      ("XOM", "49|chunk_1", "ExxonMobil lists Yellowtail, Uaru and Whiptail as Stabroek developments.")]),
    ("disney", "How did Disney’s reporting segments change from FY2022 to FY2023?",
     "Disney moved from two segments to three. Sports became separate from Entertainment, and the parks business appears under Experiences.",
     ["Disney", "reported two segments in", "FY2022", "recast under three segments in", "FY2023"],
     [("DIS", "2022", "Disney’s two segments were Disney Media and Entertainment Distribution and Disney Parks, Experiences and Products."),
      ("DIS", "2023", "Disney reported three segments — Entertainment, Sports and Experiences — and recast prior periods.")]),
]

DISNEY = {
    "2022": ("2022-11-29", "000174448922000213/dis-20221001.htm"),
    "2023": ("2023-11-21", "000174448923000216/dis-20230930.htm"),
}


def export(score_path=None):
    questions, passages, answers, scores = {}, {}, {}, {}
    for qid, question, answer, path, sources in CASES:
        questions[qid] = question
        ids, hops = [], []
        for i, (ticker, loc, summary) in enumerate(sources):
            if ticker == "DIS":
                date, doc = DISNEY[loc]
                pid, year = f"DIS FY{loc} segments", int(loc)
                url = "https://www.sec.gov/Archives/edgar/data/1744489/" + doc
            else:
                pid, year, date = f"{ticker}_10k_2024.pdf|page_{loc}", 2024, None
                url = f"https://www.sec.gov/edgar/browse/?CIK={ticker}&owner=exclude"
            ids.append(pid)
            passages[pid] = dict(dataset=DATASET, passage_id=pid, company=ticker, fiscal_year=year,
                                 filing_type="10-K", filing_date=date, section="Crosshold summary",
                                 source_url=url, text=f"{ticker} FY{year} 10-K (summary) — {summary}")
            start, relation, end = path[2*i:2*i+3]
            hops.append({"from": start, "relation": relation, "to": end, "passage_id": pid})
        answers[qid] = dict(dataset=DATASET, question_id=qid, arm="curated", answer=answer,
                            explanation=" ".join(s[2] for s in sources), citations=ids, passage_ids=ids,
                            graph_paths=[hops], cost_usd=0, latency_ms=0, input_tokens=0, output_tokens=0)
    if score_path:
        raw = json.loads(score_path.read_text())
        check_public(raw)
        if raw["dataset"] != DATASET or raw.get("judge", {}).get("model") == "offline" or not raw["arms"]:
            raise ValueError("Expected a real FinMultiHopQA score file")
        result = {k: raw[k] for k in ("dataset", "split", "population", "questions", "k", "retrieval_only")}
        result.update(arms={}, paired=[])
        if raw.get("judge"):
            result["judge"] = {"model": raw["judge"]["model"]}
        for arm, row in raw["arms"].items():
            if arm not in {"vector", "vector_filtered", "selfgraph_stock", "hybrid", "hybrid_no_walk"} or not row["complete"]:
                raise ValueError("Refusing stand-in or incomplete run")
            result["arms"][arm] = {k: row[k] for k in ("records", "missing", "complete", "overall")}
        scores[score_path.stem] = result
    return dict(questions=questions, passages=passages, answers={"curated": answers}, scores=scores)


if __name__ == "__main__":
    data = export(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    BUNDLE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
