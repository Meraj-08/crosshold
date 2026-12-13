"""The one interface between the routes and the retrieval and answer engine.

/ask, /graph and /history call an Engine and nothing else. To connect an engine, subclass Engine and
pass an instance to create_app(engine=...), or select one with CROSSHOLD_ENGINE. No route changes.
backend/generation_engine.py is the engine that calls a retrieve function plus answer generation.

PlaceholderEngine is what runs until then. It retrieves nothing and answers nothing: it returns
contract-shaped records filled with the first passages of the corpus, zero cost and zero time, and
text that says it is a placeholder. Nothing it returns is a result.
"""

from .store import nulls_last

PLACEHOLDER_ARM = "placeholder"
PLACEHOLDER_NOTICE = ("Placeholder data: no engine is connected. The passages are the first ones in the corpus, "
                      "not retrieved for this request, and every number is zero. Not a measured result.")


class Engine:
    name = "engine"
    placeholder = False

    def is_placeholder(self, route):
        """Whether this engine's response for a route ("ask", "graph" or "history") is placeholder data."""
        return self.placeholder

    def describe(self):
        """What /health reports about the engine."""
        return {"name": self.name, "placeholder": self.placeholder}

    def ask(self, dataset, question, arm, top_k, token_budget, question_id=None):
        """Answer a question. Returns an answer record (contracts/README.md section 4). May be a coroutine."""
        raise NotImplementedError

    def graph(self, dataset, question, top_k, token_budget):
        """Retrieve for a question. Returns a retrieval result (contracts/README.md section 3)."""
        raise NotImplementedError

    def history(self, dataset, company, topic, as_of):
        """A company's disclosures by fiscal period. Returns a list of periods, oldest first (a period
        with no year or no date after those that have one), each
        {"fiscal_year", "filing_type", "filing_date", "public_as_of", "disclosures": [{"passage_id", "summary"}]}.
        `public_as_of` says whether the filing was public on `as_of`; null when either date is unknown."""
        raise NotImplementedError


class PlaceholderEngine(Engine):
    name = "placeholder"
    placeholder = True

    def __init__(self, store):
        self.store = store

    def _first(self, dataset, n):
        return list((self.store.corpus(dataset) or {}).values())[:n]

    def graph(self, dataset, question, top_k, token_budget):
        passages = self._first(dataset, top_k)
        concept = "[placeholder] concept"
        hops = [{"from": p["company"], "relation": "[placeholder] relation", "to": concept, "passage_id": p["passage_id"]}
                for p in passages[:2]]
        return {"passage_ids": [p["passage_id"] for p in passages], "passages": [p["text"] for p in passages],
                "graph_paths": [hops] if hops else [], "retrieval_ms": 0, "tokens": 0}

    def ask(self, dataset, question, arm, top_k, token_budget, question_id=None):
        retrieval = self.graph(dataset, question, top_k, token_budget)
        return {"question_id": question_id, "dataset": dataset, "arm": PLACEHOLDER_ARM,
                "answer": "[placeholder] No engine is connected. This text is not an answer to the question.",
                "explanation": "[placeholder] The citations are the first passages of the corpus, not evidence for anything.",
                "citations": retrieval["passage_ids"][:2], "passage_ids": retrieval["passage_ids"],
                "graph_paths": retrieval["graph_paths"],
                "cost_usd": 0, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0}

    def history(self, dataset, company, topic, as_of):
        periods = {}
        for p in (self.store.corpus(dataset) or {}).values():
            if p.get("company") == company:
                periods.setdefault((p.get("fiscal_year"), p.get("filing_date"), p.get("filing_type")), []).append(p)
        return [{"fiscal_year": year, "filing_type": filing_type, "filing_date": filing_date,
                 "public_as_of": None if as_of is None or filing_date is None else filing_date <= as_of,
                 "disclosures": [{"passage_id": p["passage_id"], "summary": "[placeholder] Not a summary of this passage."}
                                 for p in passages[:2]]}
                for (year, filing_date, filing_type), passages in sorted(periods.items(), key=lambda kv: nulls_last(kv[0]))]
