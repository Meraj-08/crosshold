# Contracts

The interfaces both benchmarks and the frontend depend on. Change them only by agreement of both owners.

## 1. Passage (`data/<dataset>/corpus.jsonl`, one JSON object per line)

```json
{
  "passage_id": "DIS_10k_2023.pdf|page_41|chunk_2",
  "dataset": "finmultihopqa",
  "company": "DIS",
  "fiscal_year": 2023,
  "filing_type": "10-K",
  "filing_date": null,
  "section": null,
  "text": "Original passage text, unchanged.",
  "source_url": null
}
```

- `passage_id` is the id the benchmark's gold evidence uses, so retrieval can be scored against it.
- `text` is never edited by a dataset adapter. The engine adds one header line,
  `[Company: DIS | Fiscal year: FY2023 | Form 10-K]`, for every system alike.
- Unknown fields are `null`, never guessed.

## 2. Frozen files (`datasets/<dataset>/frozen/`)

| File | Content |
| --- | --- |
| `companies.json` | Companies in the corpus, chosen before any model run |
| `dev_ids.json` | Tuning questions. Never reported |
| `retrieval_ids.json` | Reported questions |
| `test_ids.json` | Optional balanced subset of the reported questions |
| `gold_passages.json` | Question id to list of gold `passage_id` |
| `manifest.json` | Seed, counts and checksums |

These do not change after the first run on that dataset.

## 3. Retrieval

```python
retrieve(question: str, dataset: str, top_k: int, token_budget: int) -> dict
```

```json
{
  "passage_ids": ["..."],
  "passages": ["..."],
  "graph_paths": [[{"from": "DIS", "relation": "Discloses", "to": "Entertainment segment", "passage_id": "..."}]],
  "retrieval_ms": 0,
  "tokens": 0
}
```

`passage_ids` is ranked best first. `graph_paths` is empty for systems that use no graph.
The function receives the question text only: no gold answers, evidence, patterns or reasoning steps.

## 4. Answer (`results/<dataset>/<arm>/answers.jsonl`)

```json
{
  "question_id": "qualitative_2hop_cross_company-00012",
  "dataset": "finmultihopqa",
  "arm": "hybrid",
  "answer": "",
  "explanation": "",
  "citations": ["passage_id"],
  "passage_ids": ["ranked retrieved ids"],
  "graph_paths": [],
  "cost_usd": 0,
  "latency_ms": 0,
  "input_tokens": 0,
  "output_tokens": 0,
  "model": "claude-sonnet-5-5",
  "transport": "claude-code"
}
```

Graders score `answer`, and score `passage_ids` and `citations` separately. The frontend reads the whole record.
`model` and `transport` (`api`, `claude-code` or `stand-in`) were added later and are optional for readers: records
written before them, and the backend's placeholder, lack them. Through `claude-code` (headless `claude -p` on a Claude
subscription) `input_tokens` include that tool's own scaffolding and `cost_usd` is a list-price equivalent, not a charge.

## 5. Arms

| Name | What it is | Owner |
| --- | --- | --- |
| `vector` | Dense vector search, the required baseline | Kamran |
| `vector_filtered` | Dense plus keyword search with a company and year filter and a reranker | Kamran |
| `selfgraph_stock` | SelfGraph retrieval as shipped | Meraj |
| `hybrid` | Graph retrieval on HydraDB plus vector search | Meraj |
| `hybrid_no_walk` | `hybrid` with the graph walk switched off | Meraj |

## 6. Evaluation rules, both benchmarks

- Same answer model, answer prompt, context token budget and passage text for every arm within a benchmark, reached
  the same way (one transport, `api` or `claude-code`, for every arm of a split; the runner refuses a mix).
- Same embedding model wherever a vector index is used.
- Same cost accounting: model tokens priced at list price, graph build reported both separately and spread across questions.
- Questions frozen before any run. Tuning on `dev_ids.json` only. The reported set runs once per arm.
- Nobody changes `engine/` while a reported run is in progress.
- A reported run is published whatever it shows.
