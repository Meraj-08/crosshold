"""Read-only replay. The public bundle is independent of the local data root."""
import json
from pathlib import Path

from .store import ApiError, Store

DATASET = "finmultihopqa"
BUNDLE = Path(__file__).with_name("demo.json")


def check_public(value):
    if isinstance(value, dict):
        if value.get("placeholder") is True:
            raise ValueError("Placeholder output is forbidden in demo mode")
        for child in value.values():
            check_public(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            check_public(child)


class Demo(Store):
    """Both Store and Engine so the normal API can serve one in-memory snapshot."""

    def __init__(self):
        self.data = json.loads(BUNDLE.read_text())
        check_public(self.data)
        if not self.data["questions"] or not self.data["answers"]["curated"]:
            raise ValueError("Empty demo bundle")

    def describe(self):
        return {"name": "demo", "placeholder": False}

    def is_placeholder(self, route):
        return False

    def check_dataset(self, dataset):
        if dataset != DATASET:
            raise ApiError(404, "unknown_dataset", "The saved demo covers FinMultiHopQA only.")

    def companies(self, dataset):
        return self.company_index(dataset)

    def questions(self, dataset):
        return self.data["questions"]

    def corpus(self, dataset):
        return self.data["passages"]

    def arms(self, dataset):
        return list(self.data["answers"])

    def answers(self, dataset, arm):
        return self.data["answers"].get(arm, {})

    def benchmarks(self, dataset):
        return self.data["finrate" if dataset == "finrate" else "scores"]

    def ask(self, dataset, question, arm, top_k, token_budget, question_id):
        for qid, text in self.questions(dataset).items():
            if question.strip().casefold() == text.casefold() and question_id in (None, qid):
                if arm in ("hybrid", "curated"):
                    return self.answers(dataset, "curated")[qid]
        raise ApiError(422, "saved_only", "Read-only demo. Choose a saved question from /questions.")

    def graph(self, dataset, question, top_k, token_budget):
        row = self.ask(dataset, question, "curated", top_k, token_budget, None)
        ids = row["passage_ids"]
        return dict(passage_ids=ids, passages=[self.passage(dataset, i)["text"] for i in ids],
                    graph_paths=row["graph_paths"], retrieval_ms=0, tokens=0)

    def history(self, dataset, company, topic, as_of):
        periods = []
        for p in self.corpus(dataset).values():
            if p["company"] != company or (topic and topic.casefold() not in p["text"].casefold()):
                continue
            date = p["filing_date"]
            periods.append(dict(fiscal_year=p["fiscal_year"], filing_type="10-K", filing_date=date,
                                public_as_of=date <= as_of if date and as_of else None,
                                disclosures=[dict(passage_id=p["passage_id"], summary=p["text"])]))
        return sorted(periods, key=lambda p: p["fiscal_year"])
