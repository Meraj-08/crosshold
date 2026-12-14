import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.demo import BUNDLE, DATASET, check_public
from backend.export_demo import export
from backend.tests.test_api import SCORES


class DemoTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {"CROSSHOLD_DEMO": "1", "CROSSHOLD_ENGINE": "generation",
                                     "CROSSHOLD_ORIGINS": "https://demo.example/"}, clear=True):
            self.client = TestClient(create_app(root="/missing", engine=object()))

    def get(self, route, **params):
        response = self.client.get("/" + route, params=dict(dataset=DATASET, **params))
        self.assertEqual(response.status_code, 200, response.text)
        check_public(response.json())
        return response.json()

    def test_snapshot(self):
        self.assertEqual(self.get("health")["engine"]["name"], "demo")
        self.get("companies")
        for score in self.get("benchmarks")["benchmarks"]:
            self.get("benchmarks", name=score["name"])
        self.assertEqual([r["questions"] for r in self.get("benchmarks")["benchmarks"]], [1948, 360])
        rows = self.client.get("/benchmarks?dataset=finrate").json()["benchmarks"]
        self.assertEqual(rows[0]["questions"], 747)
        self.assertNotIn("answer_correct", rows[0]["arms"]["vector"]["overall"]["metrics"])
        questions = self.get("questions")["questions"]
        self.assertEqual(len(questions), 4)
        for row in questions:
            question = row["question"]
            answer = self.get("compare", question_id=row["question_id"])["answers"][0]
            ask = self.client.post("/ask", json=dict(dataset=DATASET, question=question)).json()
            check_public(ask)
            self.assertEqual(ask["answer"], answer)
            graph = self.get("graph", question=question)["retrieval"]
            self.assertTrue(graph["graph_paths"])
            self.assertEqual(graph["graph_paths"], answer["graph_paths"])
            for pid in answer["citations"] + [h["passage_id"] for p in graph["graph_paths"] for h in p]:
                passage = self.get("evidence", passage_id=pid)["passage"]
                self.assertTrue(passage["source_url"].startswith("https://www.sec.gov/"))
        periods = self.get("history", company="DIS", topic="segments", as_of="2023-01-01")["periods"]
        self.assertEqual([p["public_as_of"] for p in periods], [True, False])

    def test_rejections_and_cors(self):
        response = self.client.post("/ask", json=dict(dataset=DATASET, question="Other", question_id="alba"))
        self.assertEqual(response.json()["error"]["code"], "saved_only")
        self.assertEqual(self.client.get("/questions?dataset=finrate").status_code, 404)
        for origin, expected in [("https://demo.example", 200), ("https://other.example", 400)]:
            preflight = self.client.options("/ask", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
            self.assertEqual(preflight.status_code, expected)

    def test_export(self):
        saved = json.loads(BUNDLE.read_text())
        self.assertEqual(saved, export())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scores.json"
            path.write_text(json.dumps(SCORES))
            data = export(path)
            self.assertNotIn("/home/", json.dumps(data))
            with patch("backend.demo.BUNDLE", path):
                path.write_text(json.dumps(data))
                self.setUp()
                self.assertEqual(self.get("benchmarks", name="scores")["result"]["questions"], 2)
            for extra in ({"judge": {"model": "offline"}}, {"arms": {"standin_vector": {}}},
                          {"nested": [{"placeholder": True}]}):
                path.write_text(json.dumps({**SCORES, **extra}))
                with self.assertRaises(ValueError):
                    export(path)
