"""Tests for the backend API. Run from the repository root: uv run python -m unittest discover -s backend -t .

Each test gets a small made-up data root in a temporary directory:
  finmultihopqa  companies DIS and GM, five passages, one saved scorer result, answers from two arms,
                 and a questions file with the text of q1 and of q5 (which no arm answered)
  finrate        company AAPL, one passage with a filing date, answers from one arm, no questions file
The root also holds a gold_passages.json and a reference answer that no response may ever contain, and
the questions file carries extra fields with that same secret, which must never be served.
"""
import json, shutil, tempfile, unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import ARMS, create_app
from backend.engine import PLACEHOLDER_NOTICE, Engine

FM, FR = "finmultihopqa", "finrate"
SECRET = "SECRET_GOLD"
QUESTION = "What links Disney and GM?"
ANSWER_FIELDS = {"question_id", "dataset", "arm", "answer", "explanation", "citations", "passage_ids", "graph_paths",
                 "cost_usd", "latency_ms", "input_tokens", "output_tokens"}
RETRIEVAL_FIELDS = {"passage_ids", "passages", "graph_paths", "retrieval_ms", "tokens"}


def passage(dataset, passage_id, company, year, text, filing_date=None, section=None):
    return {"passage_id": passage_id, "dataset": dataset, "company": company, "fiscal_year": year, "filing_type": "10-K",
            "filing_date": filing_date, "section": section, "text": text, "source_url": None}

def answer(dataset, arm, question_id, passage_ids):
    return {"question_id": question_id, "dataset": dataset, "arm": arm, "answer": f"{arm} says so", "explanation": "",
            "citations": passage_ids[:1], "passage_ids": passage_ids, "graph_paths": [], "cost_usd": 0.01,
            "latency_ms": 120, "input_tokens": 900, "output_tokens": 40}

CORPUS = {
    FM: [passage(FM, "DIS_10k_2022.pdf|page_3|chunk_1", "DIS", 2022, "Disney 2022 segments."),
         passage(FM, "DIS_10k_2023.pdf|page_4|chunk_1", "DIS", 2023, "Disney 2023 segments."),
         passage(FM, "DIS_10k_2023.pdf|page_4|chunk_2", "DIS", 2023, "Disney 2023 parks."),
         passage(FM, "GM_10k_2023.pdf|page_9|chunk_1", "GM", 2023, "GM 2023 joint ventures."),
         passage(FM, "GM_10k_2024.pdf|page_9|chunk_1", "GM", 2024, "GM 2024 joint ventures.")],
    FR: [passage(FR, "AAPL-2023-item7-003", "AAPL", 2023, "Apple 2023 discussion.", "2023-11-03", "Item 7")],
}
SCORES = {"dataset": FM, "split": "dev", "population": "tuning questions, never reported", "questions": 2, "k": 10,
          "retrieval_only": False, "ids_sha256": "0" * 64, "gold_sha256": "1" * 64,
          "arms": {"vector": {"answers": "/home/someone/crosshold/results/finmultihopqa/vector/answers.jsonl",
                              "records": 2, "missing": 0, "ignored_outside_split": 0, "complete": True,
                              "overall": {"n": 2, "metrics": {"recall": {"mean": 0.5, "ci95": [0.0, 1.0]}}},
                              "by": {"sector": {"Mixed": {"n": 2, "metrics": {}}}}}},
          "paired": []}


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))

def jsonl(records):
    return "".join(json.dumps(r) + "\n" for r in records)

def build_root(root):
    write(root / "datasets" / FM / "frozen" / "companies.json", ["DIS", "GM"])
    write(root / "datasets" / FM / "frozen" / "gold_passages.json", {"q1": [f"{SECRET}|page_1|chunk_1"]})
    write(root / "datasets" / FR / "frozen" / "companies.json", ["AAPL"])
    for dataset, passages in CORPUS.items():
        write(root / "data" / dataset / "corpus.jsonl", jsonl(passages))
    write(root / "data" / FM / "reference_answers.jsonl", jsonl([{"question_id": "q1", "answer": SECRET}]))
    write(root / "data" / FM / "questions.jsonl", jsonl([
        {"question_id": "q1", "question": QUESTION, "answer": SECRET, "reasoning_steps": [SECRET],
         "hops": [{"passage_id": f"{SECRET}|page_1|chunk_1"}]},
        {"question_id": "q5", "question": "A question no arm has answered."}]) + "not json\n")
    write(root / "results" / FM / "scores_dev.json", SCORES)
    write(root / "results" / FM / "notes.json", {"hello": 1})                      # not scorer output
    write(root / "results" / FM / "scores_other.json", {**SCORES, "dataset": FR})  # another dataset's result
    write(root / "results" / FM / "broken.json", "{not json")
    ids = [p["passage_id"] for p in CORPUS[FM]]
    write(root / "results" / FM / "vector" / "answers.jsonl",
          jsonl([answer(FM, "vector", "q1", ids[:2]), answer(FM, "vector", "q2", ids[2:4])]) + "not json\n")
    write(root / "results" / FM / "hybrid" / "answers.jsonl", jsonl([answer(FM, "hybrid", "q1", ids[1:3])]))
    write(root / "results" / FR / "vector" / "answers.jsonl", jsonl([answer(FR, "vector", "q1", ["AAPL-2023-item7-003"])]))


class Api(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        build_root(self.root)
        self.client = TestClient(create_app(root=self.root))

    def get(self, path, status=200, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def ask(self, status=200, **body):
        response = self.client.post("/ask", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def assertError(self, body, code):
        self.assertEqual(set(body), {"error"})
        self.assertEqual(body["error"]["code"], code)
        self.assertTrue(body["error"]["message"])


class Health(Api):
    def test_health(self):
        body = self.get("/health")
        self.assertEqual(body["engine"], {"name": "placeholder", "placeholder": True})
        self.assertEqual(body["datasets"][FM], {"corpus_passages": 5, "questions": 2, "benchmarks": 1,
                                                "arms_with_answers": ["hybrid", "vector"]})
        self.assertEqual(body["datasets"][FR], {"corpus_passages": 1, "questions": None, "benchmarks": 0,
                                                "arms_with_answers": ["vector"]})


class Companies(Api):
    def test_companies_with_filings(self):
        body = self.get("/companies", dataset=FM)
        self.assertEqual((body["dataset"], body["placeholder"], body["corpus_available"]), (FM, False, True))
        self.assertEqual(body["companies"], [
            {"company": "DIS", "fiscal_years": [2022, 2023], "passages": 3, "filings": [
                {"fiscal_year": 2022, "filing_type": "10-K", "filing_date": None, "passages": 1},
                {"fiscal_year": 2023, "filing_type": "10-K", "filing_date": None, "passages": 2}]},
            {"company": "GM", "fiscal_years": [2023, 2024], "passages": 2, "filings": [
                {"fiscal_year": 2023, "filing_type": "10-K", "filing_date": None, "passages": 1},
                {"fiscal_year": 2024, "filing_type": "10-K", "filing_date": None, "passages": 1}]}])

    def test_datasets_are_separate(self):
        self.assertEqual([c["company"] for c in self.get("/companies", dataset=FR)["companies"]], ["AAPL"])

    def test_company_list_without_a_corpus(self):
        (self.root / "data" / FM / "corpus.jsonl").unlink()
        body = self.get("/companies", dataset=FM)
        self.assertFalse(body["corpus_available"])
        self.assertEqual(body["companies"][0], {"company": "DIS", "fiscal_years": [], "passages": None, "filings": []})

    def test_errors(self):
        self.assertError(self.get("/companies", 404, dataset="nasdaq"), "unknown_dataset")
        self.assertError(self.get("/companies", 422), "invalid_request")
        shutil.rmtree(self.root / "datasets" / FR)
        shutil.rmtree(self.root / "data" / FR)
        self.assertError(self.get("/companies", 503, dataset=FR), "dataset_unavailable")


class Evidence(Api):
    def test_passage_with_filing_reference(self):
        body = self.get("/evidence", dataset=FM, passage_id="DIS_10k_2023.pdf|page_4|chunk_2")
        self.assertEqual((body["dataset"], body["placeholder"]), (FM, False))
        self.assertEqual(body["passage"], CORPUS[FM][2])
        self.assertEqual(body["filing_reference"], {
            "company": "DIS", "fiscal_year": 2023, "filing_type": "10-K", "filing_date": None, "section": None,
            "source_url": None, "source_file": "DIS_10k_2023.pdf", "page": "page_4", "chunk": "chunk_2"})

    def test_reference_for_another_id_form(self):
        ref = self.get("/evidence", dataset=FR, passage_id="AAPL-2023-item7-003")["filing_reference"]
        self.assertEqual((ref["filing_date"], ref["section"]), ("2023-11-03", "Item 7"))
        self.assertEqual((ref["source_file"], ref["page"], ref["chunk"]), (None, None, None))

    def test_errors(self):
        self.assertError(self.get("/evidence", 404, dataset=FM, passage_id="DIS_10k_2023.pdf|page_99|chunk_9"), "unknown_passage")
        self.assertError(self.get("/evidence", 404, dataset=FM, passage_id="AAPL-2023-item7-003"), "unknown_passage")
        self.assertError(self.get("/evidence", 404, dataset=FM, passage_id="../../frozen/gold_passages.json"), "unknown_passage")
        self.assertError(self.get("/evidence", 404, dataset="nasdaq", passage_id="x"), "unknown_dataset")
        self.assertError(self.get("/evidence", 422, dataset=FM), "invalid_request")
        (self.root / "data" / FM / "corpus.jsonl").unlink()
        self.assertError(self.get("/evidence", 503, dataset=FM, passage_id="DIS_10k_2023.pdf|page_4|chunk_2"), "corpus_unavailable")

    def test_a_rebuilt_corpus_is_picked_up(self):
        self.get("/evidence", 404, dataset=FM, passage_id="GM_10k_2022.pdf|page_1|chunk_1")
        new = passage(FM, "GM_10k_2022.pdf|page_1|chunk_1", "GM", 2022, "GM 2022, added later.")
        write(self.root / "data" / FM / "corpus.jsonl", jsonl(CORPUS[FM] + [new]))
        self.assertEqual(self.get("/evidence", dataset=FM, passage_id=new["passage_id"])["passage"], new)


class Benchmarks(Api):
    def test_offline_judge_flags_saved_scores(self):
        write(self.root / "results" / FM / "offline.json", {**SCORES, "judge": {"model": "offline"}})
        self.assertTrue(self.get("/benchmarks", dataset=FM)["placeholder"])
        self.assertTrue(self.get("/benchmarks", dataset=FM, name="offline")["placeholder"])
        self.assertFalse(self.get("/benchmarks", dataset=FM, name="scores_dev")["placeholder"])

    def test_list(self):
        body = self.get("/benchmarks", dataset=FM)
        self.assertEqual((body["dataset"], body["placeholder"]), (FM, False))
        self.assertEqual(body["benchmarks"], [{
            "name": "scores_dev", "split": "dev", "population": "tuning questions, never reported", "questions": 2,
            "k": 10, "retrieval_only": False,
            "arms": {"vector": {"records": 2, "missing": 0, "complete": True, "overall": SCORES["arms"]["vector"]["overall"]}}}])

    def test_one_result_in_full(self):
        body = self.get("/benchmarks", dataset=FM, name="scores_dev")
        self.assertEqual(body["name"], "scores_dev")
        self.assertEqual(body["result"]["arms"]["vector"]["by"], SCORES["arms"]["vector"]["by"])
        self.assertEqual(body["result"]["split"], "dev")

    def test_local_paths_are_not_served(self):
        for body in (self.get("/benchmarks", dataset=FM), self.get("/benchmarks", dataset=FM, name="scores_dev")):
            self.assertNotIn("/home/someone", json.dumps(body))

    def test_empty_when_nothing_is_saved(self):
        self.assertEqual(self.get("/benchmarks", dataset=FR)["benchmarks"], [])
        shutil.rmtree(self.root / "results")
        self.assertEqual(self.get("/benchmarks", dataset=FM)["benchmarks"], [])

    def test_errors(self):
        self.assertError(self.get("/benchmarks", 404, dataset=FM, name="scores_test"), "unknown_benchmark")
        self.assertError(self.get("/benchmarks", 404, dataset=FM, name="notes"), "unknown_benchmark")
        self.assertError(self.get("/benchmarks", 404, dataset=FM, name="../../datasets/finmultihopqa/frozen/gold_passages"), "unknown_benchmark")
        self.assertError(self.get("/benchmarks", 404, dataset="nasdaq"), "unknown_dataset")
        self.assertError(self.get("/benchmarks", 422), "invalid_request")


class Compare(Api):
    def test_every_arm_that_answered(self):
        body = self.get("/compare", dataset=FM, question_id="q1")
        self.assertEqual((body["dataset"], body["placeholder"], body["question_id"]), (FM, False, "q1"))
        self.assertEqual([a["arm"] for a in body["answers"]], ["hybrid", "vector"])
        self.assertEqual(body["answers"][1], answer(FM, "vector", "q1", [p["passage_id"] for p in CORPUS[FM][:2]]))
        self.assertEqual(body["missing_arms"], [])

    def test_question_text_when_the_questions_file_exists(self):
        body = self.get("/compare", dataset=FM, question_id="q1")
        self.assertEqual(body["question"], QUESTION)
        self.assertEqual(set(body), {"dataset", "placeholder", "question_id", "question", "answers", "missing_arms"})
        self.assertIsNone(self.get("/compare", dataset=FM, question_id="q2")["question"])  # answered, but no text exported

    def test_as_before_when_there_is_no_questions_file(self):
        body = self.get("/compare", dataset=FR, question_id="q1")
        self.assertEqual(set(body), {"dataset", "placeholder", "question_id", "answers", "missing_arms"})
        (self.root / "data" / FM / "questions.jsonl").unlink()
        body = self.get("/compare", dataset=FM, question_id="q1")
        self.assertEqual(set(body), {"dataset", "placeholder", "question_id", "answers", "missing_arms"})
        self.assertEqual([a["arm"] for a in body["answers"]], ["hybrid", "vector"])

    def test_question_text_is_per_dataset(self):
        write(self.root / "data" / FR / "questions.jsonl", jsonl([{"question_id": "q1", "question": "An Apple question."}]))
        self.assertEqual(self.get("/compare", dataset=FR, question_id="q1")["question"], "An Apple question.")
        self.assertEqual(self.get("/compare", dataset=FM, question_id="q1")["question"], QUESTION)

    def test_a_question_with_text_but_no_saved_answer_is_still_unknown(self):
        self.assertError(self.get("/compare", 404, dataset=FM, question_id="q5"), "unknown_question")

    def test_an_arm_without_this_question(self):
        body = self.get("/compare", dataset=FM, question_id="q2")
        self.assertEqual(([a["arm"] for a in body["answers"]], body["missing_arms"]), (["vector"], ["hybrid"]))

    def test_chosen_arms(self):
        body = self.client.get("/compare", params=[("dataset", FM), ("question_id", "q1"), ("arm", "vector")]).json()
        self.assertEqual([a["arm"] for a in body["answers"]], ["vector"])
        body = self.client.get("/compare", params=[("dataset", FM), ("question_id", "q2"), ("arm", "vector"), ("arm", "hybrid")]).json()
        self.assertEqual(([a["arm"] for a in body["answers"]], body["missing_arms"]), (["vector"], ["hybrid"]))

    def test_datasets_are_separate(self):
        body = self.get("/compare", dataset=FR, question_id="q1")
        self.assertEqual([(a["dataset"], a["passage_ids"]) for a in body["answers"]], [(FR, ["AAPL-2023-item7-003"])])
        self.assertError(self.get("/compare", 404, dataset=FR, question_id="q2"), "unknown_question")

    def test_errors(self):
        self.assertError(self.get("/compare", 404, dataset=FM, question_id="q9"), "unknown_question")
        self.assertError(self.get("/compare", 404, dataset=FM, question_id="q1", arm="selfgraph_stock"), "unknown_arm")
        self.assertError(self.get("/compare", 422, dataset=FM, question_id="q1", arm="../vector"), "invalid_request")
        self.assertError(self.get("/compare", 404, dataset="nasdaq", question_id="q1"), "unknown_dataset")
        self.assertError(self.get("/compare", 422, dataset=FM), "invalid_request")
        shutil.rmtree(self.root / "results")
        self.assertError(self.get("/compare", 404, dataset=FM, question_id="q1"), "unknown_question")


class Questions(Api):
    def test_text_and_answering_arms(self):
        body = self.get("/questions", dataset=FM)
        self.assertEqual((body["dataset"], body["questions_file"], body["total"], body["arms"]), (FM, True, 3, ["hybrid", "vector"]))
        self.assertEqual(body["questions"], [
            {"question_id": "q1", "question": QUESTION, "arms": ["hybrid", "vector"]},
            {"question_id": "q5", "question": "A question no arm has answered.", "arms": []},
            {"question_id": "q2", "question": None, "arms": ["vector"]}])

    def test_search_answered_and_paging(self):
        self.assertEqual([r["question_id"] for r in self.get("/questions", dataset=FM, q="disney")["questions"]], ["q1"])
        self.assertEqual([r["question_id"] for r in self.get("/questions", dataset=FM, answered="true")["questions"]], ["q1", "q2"])
        body = self.get("/questions", dataset=FM, limit=1, offset=1)
        self.assertEqual((body["total"], body["offset"], [r["question_id"] for r in body["questions"]]), (3, 1, ["q5"]))

    def test_without_a_questions_file(self):
        body = self.get("/questions", dataset=FR)
        self.assertEqual((body["questions_file"], body["questions"]), (False, [{"question_id": "q1", "question": None, "arms": ["vector"]}]))

    def test_only_id_and_text_are_served(self):
        self.assertNotIn(SECRET, json.dumps(self.get("/questions", dataset=FM)))

    def test_errors(self):
        self.assertError(self.get("/questions", 404, dataset="nasdaq"), "unknown_dataset")
        self.assertError(self.get("/questions", 422, dataset=FM, limit=0), "invalid_request")


class Ask(Api):
    def test_placeholder_answer_record(self):
        body = self.ask(dataset=FM, question="What links DIS and GM?", top_k=3)
        self.assertEqual((body["dataset"], body["placeholder"], body["notice"]), (FM, True, PLACEHOLDER_NOTICE))
        record = body["answer"]
        self.assertEqual(set(record), ANSWER_FIELDS)
        self.assertEqual((record["dataset"], record["arm"], record["question_id"]), (FM, "placeholder", None))
        self.assertNotIn(record["arm"], ARMS)
        self.assertTrue(record["answer"].startswith("[placeholder]") and record["explanation"].startswith("[placeholder]"))
        self.assertEqual([record[k] for k in ("cost_usd", "latency_ms", "input_tokens", "output_tokens")], [0, 0, 0, 0])
        self.assertEqual(record["passage_ids"], [p["passage_id"] for p in CORPUS[FM][:3]])
        self.assertTrue(set(record["citations"]) <= set(record["passage_ids"]))
        self.assertEqual(body["request"], {"dataset": FM, "question": "What links DIS and GM?", "arm": "hybrid", "top_k": 3,
                                           "token_budget": 6000, "question_id": None})

    def test_cited_passages_open_in_evidence(self):
        for passage_id in self.ask(dataset=FM, question="x")["answer"]["citations"]:
            self.get("/evidence", dataset=FM, passage_id=passage_id)

    def test_datasets_are_separate(self):
        record = self.ask(dataset=FR, question="x", arm="vector", question_id="q7")["answer"]
        self.assertEqual((record["dataset"], record["passage_ids"], record["question_id"]), (FR, ["AAPL-2023-item7-003"], "q7"))

    def test_without_a_corpus(self):
        (self.root / "data" / FM / "corpus.jsonl").unlink()
        body = self.ask(dataset=FM, question="x")
        self.assertTrue(body["placeholder"])
        self.assertEqual((body["answer"]["passage_ids"], body["answer"]["citations"], body["answer"]["graph_paths"]), ([], [], []))

    def test_errors(self):
        self.assertError(self.ask(404, dataset="nasdaq", question="x"), "unknown_dataset")
        self.assertError(self.ask(422, dataset=FM, question=""), "invalid_request")
        self.assertError(self.ask(422, dataset=FM), "invalid_request")
        self.assertError(self.ask(422, question="x"), "invalid_request")
        self.assertError(self.ask(422, dataset=FM, question="x", top_k=0), "invalid_request")
        self.assertError(self.ask(422, dataset=FM, question="x", token_budget=0), "invalid_request")
        self.assertError(self.ask(422, dataset=FM, question="x", arm="placeholder"), "invalid_request")
        self.assertEqual(self.client.get("/ask", params={"dataset": FM, "question": "x"}).status_code, 405)


class Graph(Api):
    def test_placeholder_retrieval(self):
        body = self.get("/graph", dataset=FM, question="What links DIS and GM?", top_k=4)
        self.assertEqual((body["dataset"], body["placeholder"], body["notice"]), (FM, True, PLACEHOLDER_NOTICE))
        retrieval = body["retrieval"]
        self.assertEqual(set(retrieval), RETRIEVAL_FIELDS)
        self.assertEqual(retrieval["passage_ids"], [p["passage_id"] for p in CORPUS[FM][:4]])
        self.assertEqual(retrieval["passages"], [p["text"] for p in CORPUS[FM][:4]])
        self.assertEqual((retrieval["retrieval_ms"], retrieval["tokens"]), (0, 0))
        self.assertEqual(len(retrieval["graph_paths"]), 1)
        for hop in retrieval["graph_paths"][0]:
            self.assertEqual(set(hop), {"from", "relation", "to", "passage_id"})
            self.assertIn(hop["passage_id"], retrieval["passage_ids"])
            self.assertIn("[placeholder]", hop["to"] + hop["relation"])

    def test_errors(self):
        self.assertError(self.get("/graph", 404, dataset="nasdaq", question="x"), "unknown_dataset")
        self.assertError(self.get("/graph", 422, dataset=FM), "invalid_request")
        self.assertError(self.get("/graph", 422, dataset=FM, question="x", top_k=51), "invalid_request")


class History(Api):
    def test_placeholder_periods(self):
        body = self.get("/history", dataset=FM, company="DIS", topic="segments", as_of="2024-01-31")
        self.assertEqual((body["dataset"], body["placeholder"], body["notice"]), (FM, True, PLACEHOLDER_NOTICE))
        self.assertEqual((body["company"], body["topic"], body["as_of"]), ("DIS", "segments", "2024-01-31"))
        self.assertEqual([(p["fiscal_year"], p["filing_type"], p["filing_date"], p["public_as_of"]) for p in body["periods"]],
                         [(2022, "10-K", None, None), (2023, "10-K", None, None)])
        self.assertEqual([d["passage_id"] for d in body["periods"][1]["disclosures"]],
                         ["DIS_10k_2023.pdf|page_4|chunk_1", "DIS_10k_2023.pdf|page_4|chunk_2"])
        self.assertTrue(all(d["summary"].startswith("[placeholder]") for p in body["periods"] for d in p["disclosures"]))

    def test_publication_date_against_as_of(self):
        public = lambda **kw: [p["public_as_of"] for p in self.get("/history", dataset=FR, company="AAPL", **kw)["periods"]]
        self.assertEqual((public(as_of="2023-12-01"), public(as_of="2023-11-03"), public(as_of="2023-01-01"), public()),
                         ([True], [True], [False], [None]))

    def test_errors(self):
        self.assertError(self.get("/history", 404, dataset=FM, company="AAPL"), "unknown_company")
        self.assertError(self.get("/history", 404, dataset="nasdaq", company="DIS"), "unknown_dataset")
        self.assertError(self.get("/history", 422, dataset=FM, company="DIS", as_of="31/01/2024"), "invalid_request")
        self.assertError(self.get("/history", 422, dataset=FM), "invalid_request")


class EngineSwap(Api):
    """A real engine goes in through create_app(engine=...) and the routes stay as they are."""

    class Fixed(Engine):
        name = "fixed"

        def ask(self, dataset, question, arm, top_k, token_budget, question_id=None):
            return {"question_id": question_id, "dataset": dataset, "arm": arm, "answer": f"answer to {question}"}

        def graph(self, dataset, question, top_k, token_budget):
            return {"passage_ids": [f"top {top_k} within {token_budget}"]}

        def history(self, dataset, company, topic, as_of):
            return [{"fiscal_year": 2023, "company": company, "topic": topic, "as_of": as_of}]

    def setUp(self):
        super().setUp()
        self.client = TestClient(create_app(root=self.root, engine=self.Fixed()))

    def test_routes_serve_the_engine(self):
        body = self.ask(dataset=FM, question="why", arm="vector", question_id="q1")
        self.assertEqual((body["placeholder"], "notice" in body), (False, False))
        self.assertEqual(body["answer"], {"question_id": "q1", "dataset": FM, "arm": "vector", "answer": "answer to why"})
        self.assertEqual(self.get("/graph", dataset=FM, question="why", top_k=7, token_budget=900)["retrieval"],
                         {"passage_ids": ["top 7 within 900"]})
        body = self.get("/history", dataset=FM, company="GM", topic="ventures", as_of="2024-02-01")
        self.assertEqual((body["placeholder"], body["periods"]),
                         (False, [{"fiscal_year": 2023, "company": "GM", "topic": "ventures", "as_of": "2024-02-01"}]))
        self.assertEqual(self.get("/health")["engine"], {"name": "fixed", "placeholder": False})

    def test_requests_are_still_checked(self):
        self.assertError(self.ask(404, dataset="nasdaq", question="why"), "unknown_dataset")
        self.assertError(self.get("/history", 404, dataset=FM, company="AAPL"), "unknown_company")


ODD = "\u2028 line separator, \u2029 paragraph separator, \x85 next line, \x0c form feed"   # str.splitlines() breaks on all four


class OddCharacters(Api):
    """Files written with ensure_ascii=False keep these characters unescaped inside a string. Only the
    newline ends a record."""

    def setUp(self):
        super().setUp()
        self.passage = passage(FM, "GM_10k_2022.pdf|page_1|chunk_1", "GM", 2022, f"GM 2022 text with {ODD}.")
        self.question = f"A question with {ODD}?"
        self.answer = {**answer(FM, "vector", "q7", [self.passage["passage_id"]]), "answer": f"An answer with {ODD}."}
        raw = lambda records: "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        write(self.root / "data" / FM / "corpus.jsonl", raw(CORPUS[FM] + [self.passage]))
        write(self.root / "data" / FM / "questions.jsonl", raw([{"question_id": "q7", "question": self.question},
                                                              {"question_id": "q1", "question": QUESTION}]))
        write(self.root / "results" / FM / "vector" / "answers.jsonl", raw([self.answer, answer(FM, "vector", "q1", [])]))
        for name in ("corpus.jsonl", "questions.jsonl"):
            text = (self.root / "data" / FM / name).read_text()
            self.assertIn("\u2028", text)                                  # really unescaped in the file
            self.assertGreater(len(text.splitlines()), text.count("\n"))   # so splitlines() would cut a record in two

    def test_a_passage_with_them_is_one_passage(self):
        self.assertEqual(self.get("/evidence", dataset=FM, passage_id=self.passage["passage_id"])["passage"], self.passage)
        self.assertEqual(self.get("/health")["datasets"][FM]["corpus_passages"], 6)
        gm = self.get("/companies", dataset=FM)["companies"][1]
        self.assertEqual((gm["company"], gm["passages"], gm["fiscal_years"]), ("GM", 3, [2022, 2023, 2024]))

    def test_a_question_and_an_answer_with_them_are_whole(self):
        body = self.get("/compare", dataset=FM, question_id="q7")
        self.assertEqual((body["question"], body["answers"]), (self.question, [self.answer]))
        self.assertEqual(self.get("/health")["datasets"][FM]["questions"], 2)
        self.assertEqual(self.get("/compare", dataset=FM, question_id="q1")["question"], QUESTION)   # the record after it is intact

    def test_the_placeholder_engine_reads_the_same_corpus(self):
        ids = self.ask(dataset=FM, question="x", top_k=50)["answer"]["passage_ids"]
        self.assertEqual((len(ids), self.passage["passage_id"] in ids), (6, True))


class NullFields(Api):
    """The contract lets unknown fields be null. Ordering must not fail on them: nulls sort last."""

    def setUp(self):
        super().setUp()
        extra = [passage(FM, "GM-undated-a", "GM", None, "GM, year unknown."),
                 passage(FM, "GM-2023-dated", "GM", 2023, "GM 2023, filed on a known date.", filing_date="2024-01-30"),
                 {**passage(FM, "GM-2023-no-form", "GM", 2023, "GM 2023, form unknown."), "filing_type": None},
                 passage(FM, "DIS-undated", "DIS", None, "Disney, year unknown.", filing_date="2021-11-24")]
        write(self.root / "data" / FM / "corpus.jsonl", jsonl(CORPUS[FM] + extra))

    def test_companies_orders_filings_with_nulls_last(self):
        gm = self.get("/companies", dataset=FM)["companies"][1]
        self.assertEqual(gm["fiscal_years"], [2023, 2024, None])
        self.assertEqual([(f["fiscal_year"], f["filing_type"], f["filing_date"], f["passages"]) for f in gm["filings"]],
                         [(2023, "10-K", "2024-01-30", 1), (2023, "10-K", None, 1), (2023, None, None, 1),
                          (2024, "10-K", None, 1), (None, "10-K", None, 1)])
        self.assertEqual(gm["passages"], 5)

    def test_history_orders_periods_with_nulls_last(self):
        periods = self.get("/history", dataset=FM, company="GM", as_of="2024-06-30")["periods"]
        self.assertEqual([(p["fiscal_year"], p["filing_date"], p["filing_type"], p["public_as_of"]) for p in periods],
                         [(2023, "2024-01-30", "10-K", True), (2023, None, "10-K", None), (2023, None, None, None),
                          (2024, None, "10-K", None), (None, None, "10-K", None)])
        dis = self.get("/history", dataset=FM, company="DIS")["periods"]
        self.assertEqual([(p["fiscal_year"], p["filing_date"]) for p in dis], [(2022, None), (2023, None), (None, "2021-11-24")])

    def test_a_company_missing_from_a_passage_does_not_break_the_list(self):
        (self.root / "datasets" / FM / "frozen" / "companies.json").unlink()
        write(self.root / "data" / FM / "corpus.jsonl", jsonl(CORPUS[FM] + [passage(FM, "nobody-1", None, None, "No company.")]))
        self.assertEqual([c["company"] for c in self.get("/companies", dataset=FM)["companies"]], ["DIS", "GM", None])

    def test_the_sort_key_never_compares_a_null_with_a_value(self):
        from backend.store import nulls_last
        rows = [(2023, None), (None, "b"), (2022, "a"), (None, None), (2023, "a")]
        self.assertEqual(sorted(rows, key=nulls_last), [(2022, "a"), (2023, "a"), (2023, None), (None, "b"), (None, None)])
        with self.assertRaises(TypeError):
            sorted(rows)                                                   # what the plain sort did


class GoldStaysOut(Api):
    def test_no_response_carries_gold_or_reference_answers(self):
        bodies = [self.get("/health"), self.ask(dataset=FM, question="q1", top_k=50, question_id="q1"),
                  self.get("/graph", dataset=FM, question="q1", top_k=50), self.get("/benchmarks", dataset=FM),
                  self.get("/benchmarks", dataset=FM, name="scores_dev"), self.get("/compare", dataset=FM, question_id="q1")]
        for dataset in (FM, FR):
            companies = self.get("/companies", dataset=dataset)
            bodies.append(companies)
            bodies += [self.get("/history", dataset=dataset, company=c["company"]) for c in companies["companies"]]
            bodies += [self.get("/evidence", dataset=dataset, passage_id=p["passage_id"]) for p in CORPUS[dataset]]
        for path in ("/evidence", "/compare", "/benchmarks"):
            for probe in ("gold_passages", "gold_passages.json", f"{SECRET}|page_1|chunk_1"):
                bodies.append(self.client.get(path, params={"dataset": FM, "passage_id": probe, "question_id": probe, "name": probe}).json())
        text = json.dumps(bodies)
        self.assertGreater(len(bodies), 20)
        self.assertNotIn(SECRET, text.replace(json.dumps(f"{SECRET}|page_1|chunk_1")[1:-1], ""))  # an echoed probe is not a leak

    def test_only_the_question_text_is_taken_from_the_questions_file(self):
        """The fixture's questions file also holds an answer, reasoning steps and evidence for q1."""
        self.assertIn(SECRET, (self.root / "data" / FM / "questions.jsonl").read_text())
        body = self.get("/compare", dataset=FM, question_id="q1")
        self.assertEqual(body["question"], QUESTION)
        self.assertNotIn(SECRET, json.dumps([body, self.get("/health")]))
        for field in ("answer", "reasoning_steps", "hops"):
            self.assertNotIn(field, set(body) - {"answers"})

    def test_the_service_never_names_the_gold_files(self):
        for source in Path(__file__).resolve().parent.parent.glob("*.py"):
            for word in ("gold_passages", "test.parquet", "reference_answers"):
                self.assertNotIn(word, source.read_text().replace("gold passages", ""), f"{source.name} mentions {word}")

    def test_unknown_routes_use_the_same_error_shape(self):
        self.assertError(self.get("/gold", 404), "not_found")


if __name__ == "__main__":
    unittest.main()
