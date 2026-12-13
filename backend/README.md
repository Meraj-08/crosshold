# Crosshold backend API

A read-only HTTP service for the frontend. Four routes serve files that already exist on disk. Three routes
(`/ask`, `/graph`, `/history`) need the engine, which is not built yet: they return **placeholder data**, marked
`"placeholder": true`, that has the right shape and means nothing.

It makes no model call and needs neither HydraDB nor SelfGraph.

## Run and test

From the repository root. Dependencies come from the project's uv environment (`pyproject.toml`, `uv.lock`):

```bash
uv sync
make serve                  # http://127.0.0.1:8000, reloads on change; PORT=8080 to move it
make test-backend
```

Without `make`: `uv run python -m uvicorn backend.app:app --reload` and
`uv run python -m unittest discover -s backend -t .`. The tests need `httpx2`, which is in the `dev` group that
`uv sync` installs by default.
Interactive documentation is served at `/docs`.

Requests from a page on `localhost` or `127.0.0.1`, any port, are allowed by CORS.

## What it reads

| File | Used by |
| --- | --- |
| `datasets/<dataset>/frozen/companies.json` | `/companies`, `/history` |
| `data/<dataset>/corpus.jsonl` | `/companies`, `/evidence`, and the placeholders |
| `results/<dataset>/*.json` (output of `evaluation/<dataset>/score.py --out`) | `/benchmarks` |
| `results/<dataset>/<arm>/answers.jsonl` | `/compare` |

Files are re-read when they change. The service opens nothing else: not the gold passages, not the reference
answers, not the benchmark source file. Set `CROSSHOLD_ROOT` to serve another directory with the same layout.

## Conventions

- **Dataset.** Every route takes `dataset` explicitly: `finmultihopqa` or `finrate`. Nothing is shared between
  datasets.
- **Envelope.** Every successful response is an object with `dataset` and `placeholder`. When `placeholder` is
  `true` it also has a `notice` saying so in words.
- **Errors.** `{"error": {"code": "...", "message": "..."}}`:

| Status | `code` | When |
| --- | --- | --- |
| 404 | `unknown_dataset` | `dataset` is not one of the two |
| 404 | `unknown_passage`, `unknown_question`, `unknown_arm`, `unknown_company`, `unknown_benchmark` | The named thing does not exist in that dataset |
| 404 | `not_found` | No such route |
| 422 | `invalid_request` | A parameter is missing or malformed |
| 503 | `corpus_unavailable`, `dataset_unavailable` | The dataset is known but its files are not on disk yet |

## Routes served from files

### `GET /companies?dataset=`

```json
{
  "dataset": "finmultihopqa",
  "placeholder": false,
  "corpus_available": true,
  "companies": [
    {
      "company": "DIS",
      "fiscal_years": [2022, 2023, 2024],
      "passages": 164,
      "filings": [
        {"fiscal_year": 2022, "filing_type": "10-K", "filing_date": null, "passages": 63}
      ]
    }
  ]
}
```

Without a corpus on disk the companies are still listed, with `corpus_available: false`, `passages: null` and no
filings. `fiscal_year` is the benchmark's label; for FinMultiHopQA it is the year in the file name, which is not
the fiscal period for every filing.

### `GET /evidence?dataset=&passage_id=`

One passage, exactly as in the corpus, and where it comes from in the filing. URL-encode the id (`|` is `%7C`).

```json
{
  "dataset": "finmultihopqa",
  "placeholder": false,
  "passage": {
    "passage_id": "DIS_10k_2023.pdf|page_41|chunk_2",
    "dataset": "finmultihopqa",
    "company": "DIS",
    "fiscal_year": 2023,
    "filing_type": "10-K",
    "filing_date": null,
    "section": null,
    "text": "Original passage text, unchanged.",
    "source_url": null
  },
  "filing_reference": {
    "company": "DIS", "fiscal_year": 2023, "filing_type": "10-K", "filing_date": null, "section": null,
    "source_url": null, "source_file": "DIS_10k_2023.pdf", "page": "page_41", "chunk": "chunk_2"
  }
}
```

`source_file`, `page` and `chunk` are read from ids of the form `<file>.pdf|<page>|<chunk>` and are `null` for any
other id form.

### `GET /benchmarks?dataset=[&name=]`

Saved scorer results. An empty list when none exist.

```json
{
  "dataset": "finmultihopqa",
  "placeholder": false,
  "benchmarks": [
    {
      "name": "scores_test",
      "split": "test",
      "population": "balanced subset of the reported questions",
      "questions": 360,
      "k": 10,
      "retrieval_only": false,
      "arms": {
        "hybrid": {"records": 360, "missing": 0, "complete": true, "overall": {"n": 360, "metrics": {}, "cost": {}}}
      }
    }
  ]
}
```

`name` is the file name without `.json`. With `name=scores_test` the response is
`{"dataset", "placeholder", "name", "result"}`, where `result` is the whole file: every breakdown and paired
comparison, as described in [evaluation/finmultihopqa/README.md](../evaluation/finmultihopqa/README.md). JSON files
that are not scorer output for this dataset are left out. The local path the scorer records for each answers file
is removed.

### `GET /compare?dataset=&question_id=[&arm=...]`

The saved answer records of several arms for one question. `arm` may be repeated; without it, every arm that has
saved answers is used.

```json
{
  "dataset": "finmultihopqa",
  "placeholder": false,
  "question_id": "qualitative_2hop_cross_company-00012",
  "answers": [
    {"question_id": "qualitative_2hop_cross_company-00012", "dataset": "finmultihopqa", "arm": "hybrid",
     "answer": "", "explanation": "", "citations": [], "passage_ids": [], "graph_paths": [],
     "cost_usd": 0, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0}
  ],
  "missing_arms": ["vector"]
}
```

Each item of `answers` is a record from `answers.jsonl`, unchanged. `missing_arms` lists arms that have no record
for the question. `unknown_question` means no arm has one; `unknown_arm` means a requested arm has no saved answers.

## Routes served by the engine (placeholder for now)

These three call one interface, `Engine` in [engine.py](engine.py). The real engine is connected with
`create_app(engine=...)`; the routes, parameters and response shapes stay the same and `placeholder` becomes
`false`.

Until then `PlaceholderEngine` answers. It takes the first passages of the corpus in id order, whatever the
question, so that the ids are real and open in `/evidence`. Its text starts with `[placeholder]`, every cost, time
and token count is 0, and its answer records carry `"arm": "placeholder"`, which is not an arm. Do not save its
output under `results/`.

### `POST /ask`

Body: `dataset` and `question` are required. `arm` (default `hybrid`) is one of the five arms in the contract;
`top_k` (default 10, 1 to 50); `token_budget` (default 4000); `question_id` (default `null`).

```json
{
  "dataset": "finmultihopqa",
  "placeholder": true,
  "notice": "Placeholder data: no engine is connected. ...",
  "request": {"dataset": "finmultihopqa", "question": "What links CVX and XOM?", "arm": "hybrid",
              "top_k": 10, "token_budget": 4000, "question_id": null},
  "answer": {
    "question_id": null,
    "dataset": "finmultihopqa",
    "arm": "placeholder",
    "answer": "[placeholder] No engine is connected. This text is not an answer to the question.",
    "explanation": "[placeholder] The citations are the first passages of the corpus, not evidence for anything.",
    "citations": ["COP_10k_2022.pdf|page_100|chunk_3"],
    "passage_ids": ["COP_10k_2022.pdf|page_100|chunk_3"],
    "graph_paths": [[{"from": "COP", "relation": "[placeholder] relation", "to": "[placeholder] concept",
                      "passage_id": "COP_10k_2022.pdf|page_100|chunk_3"}]],
    "cost_usd": 0, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0
  }
}
```

`answer` is an answer record as in the contract, section 4.

### `GET /graph?dataset=&question=[&top_k=&token_budget=]`

```json
{
  "dataset": "finmultihopqa",
  "placeholder": true,
  "notice": "Placeholder data: no engine is connected. ...",
  "question": "What links CVX and XOM?",
  "retrieval": {
    "passage_ids": ["COP_10k_2022.pdf|page_100|chunk_3"],
    "passages": ["Original passage text, unchanged."],
    "graph_paths": [[{"from": "COP", "relation": "[placeholder] relation", "to": "[placeholder] concept",
                      "passage_id": "COP_10k_2022.pdf|page_100|chunk_3"}]],
    "retrieval_ms": 0,
    "tokens": 0
  }
}
```

`retrieval` is a retrieval result as in the contract, section 3. `passages` holds the passage texts in the order
of `passage_ids`.

### `GET /history?dataset=&company=[&topic=&as_of=YYYY-MM-DD]`

A company's disclosures by fiscal period, oldest first.

```json
{
  "dataset": "finmultihopqa",
  "placeholder": true,
  "notice": "Placeholder data: no engine is connected. ...",
  "company": "DIS",
  "topic": "segments",
  "as_of": "2024-01-31",
  "periods": [
    {
      "fiscal_year": 2023,
      "filing_type": "10-K",
      "filing_date": null,
      "public_as_of": null,
      "disclosures": [
        {"passage_id": "DIS_10k_2023.pdf|page_114|chunk_3", "summary": "[placeholder] Not a summary of this passage."}
      ]
    }
  ]
}
```

`public_as_of` says whether the filing was already public on `as_of`: `true`, `false`, or `null` when `as_of` is
not given or the filing date is unknown. The periods and filing dates in the placeholder are real corpus metadata;
the choice of passages and the summaries are not.

### `GET /health`

The engine in use and what is on disk for each dataset.

## Choices to confirm

No contract fixes these. They are what the service does until both owners agree otherwise.

1. The envelope: `dataset` and `placeholder` on every response, with the contract object under `answer` or
   `retrieval` instead of at the top level.
2. A placeholder answer record carries `"arm": "placeholder"`, outside the contract's list of arms, so that it
   cannot pass for a run of a real arm.
3. `/benchmarks` lists a summary per saved result and returns the whole file only when asked by `name`.
4. `/compare` returns records unchanged under `answers`, with `missing_arms` beside them.
5. The `/history` response, including `public_as_of`.
6. `filing_reference` on `/evidence`.
7. The request defaults `top_k` 10 and `token_budget` 4000. They are not the benchmark's settings.
8. `/ask` is a POST with a JSON body; every other route is a GET with query parameters.
