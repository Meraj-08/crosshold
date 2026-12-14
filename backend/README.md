# Crosshold backend API

A read-only HTTP service for the frontend. Four routes serve files that already exist on disk. Three routes
(`/ask`, `/graph`, `/history`) need the engine, which is not built yet: they return **placeholder data**, marked
`"placeholder": true`, that has the right shape and means nothing.

It makes no model call and needs neither HydraDB nor SelfGraph.

## Live mode (`CROSSHOLD_MODE=live`): public `/ask` for any typed question

[live.py](live.py) serves only `GET /health` and `POST /ask`, with the frozen `freeze-fmqa-v2` configuration
unchanged: the `hybrid` arm (`engine.hybrid.arms:hybrid`, top 10, 6,000-token context) and `claude-sonnet-5-5` through
the Anthropic API (effort `low`, at most 8,000 output tokens, the fixed system prompt; the question goes only into the
user message, no tools). The graph, vector index and reranker load once at startup in the background and are warmed
with one retrieval; `/health` says `"ready": true` when done.

```sh
docker build -f Dockerfile.live -t crosshold-live .
docker run -p 7860:7860 -v ~/crosshold-live-data:/data:ro -e ANTHROPIC_API_KEY crosshold-live
curl -s localhost:7860/health
curl -s localhost:7860/ask -H 'content-type: application/json' -d '{"question": "How did Chevron'"'"'s upstream earnings change in 2023?"}'
```

`POST /ask {"question": "..."}` (1–500 characters; nothing else in the body is read) returns `status: "ok"`, the
answer and explanation, `citations`, `evidence` (per cited passage: a snippet of at most 300 characters and its
filing reference), `retrieved` (the 10 passage ids with filing references, no text), `graph_paths`, `cost_usd`,
`latency_ms`, tokens, `budget_remaining_usd` and the licence line. Every refusal is JSON with `fallback: true`:

| HTTP | `status` | When |
| --- | --- | --- |
| 503 | `warming` | the engine is still loading |
| 503 | `capped` | the next call could pass today's cap (no model call is made) |
| 429 | `rate_limited` | more than 5 questions a minute or 30 a day from one address |
| 429 | `busy` | 2 questions already in flight |
| 422 | `invalid` | missing, empty, non-string or over-long question, or a body that is not JSON |
| 504 | `timeout` | no answer within 120 s |
| 502, 500, 503 | `error` | a model, retrieval or startup error (its type is logged; its text is never returned) |

Guards and settings (environment):

| Variable | Default | |
| --- | --- | --- |
| `CROSSHOLD_DAILY_CAP_USD` | `10` | spend per **UTC day**. Each call reserves its worst case (full context plus 8,000 output tokens, about $0.13) before it is made and settles to its real cost after; a failed call counts its worst case. Persisted in `$CROSSHOLD_STATE/ledger.json` |
| `CROSSHOLD_RATE_PER_MIN`, `CROSSHOLD_RATE_PER_DAY` | `5`, `30` | per client address |
| `CROSSHOLD_TRUST_PROXY` | off (including Docker) | use the last `X-Forwarded-For` entry, the one the host's proxy appends |
| `CROSSHOLD_CONCURRENCY`, `CROSSHOLD_TIMEOUT_S` | `2`, `120` | questions in flight (graph retrieval runs one at a time); seconds per question |
| `CROSSHOLD_ORIGINS` | none | extra CORS origins. Always allowed: `https://crosshold.vercel.app` and this team's Vercel previews |
| `ANTHROPIC_API_KEY` | required | read by the Anthropic client only; never logged or returned. Use a separate key with a console spend limit |

**Text exposed.** FinMultiHopQA's corpus is CC BY-NC 4.0 (non-commercial, attribution). The server returns the model's
answer and explanation, for each cited passage a snippet of at most 300 characters with its filing reference, entity
and relation names on graph paths, and passage ids: never whole passages, benchmark questions or reference answers.
`/health` carries the licence and attribution notice; every answer carries the licence line.

**Data** is never in the image or the repository. The container expects, mounted at `/data` or downloaded there at
startup from a private Hugging Face dataset (`CROSSHOLD_DATA_REPO` plus the `HF_TOKEN` secret):
`data/finmultihopqa/corpus.jsonl`, `vector/finmultihopqa/…` (index v2), `fastembed/` (embedding and reranker models)
and `graph/fmqa-sonnet55-full-70ce62d-a71e.kuzu`: 1.6 GB in all. The graph is copied into the container's state
directory before it is opened, so the mounted original is never modified.

**Measured** (Docker on an Apple-silicon Mac, CPU only, image 847 MB): cold start to ready 67 s (59 s loading and
warming); memory 2.3 GB warm, 2.5 GB after a question. Four real questions: 16–22 s each (retrieval about 3–5 s, the
rest generation), $0.023–$0.028 each (9,700–11,400 input tokens, 260–485 output tokens), so the $10 cap allows
about 350–400 questions a day.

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
| `data/<dataset>/questions.jsonl`, if present (**proposed**, see below) | `/compare` |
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
| 503 | `model_unavailable`, `spending_cap_reached` | Generation engine only: no saved reply and no permission to call the model, or the cap is reached |
| 502 | `retrieval_error`, `model_error` | Generation engine only: the retrieve function returned a passage outside the corpus, or the model call failed |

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

Saved scorer results. An empty list when none exist. Offline judge output and saved stand-in arms carry a placeholder notice.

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

When the dataset has a questions file (see the proposed addition below), the response also carries
`"question"`: the question text, or `null` if the file has no text for that id. Without the file the key is absent
and the response is exactly as shown above.

## Routes served by the engine (placeholder by default)

These three call one interface, `Engine` in [engine.py](engine.py). An engine is connected with
`create_app(engine=...)` or selected with `CROSSHOLD_ENGINE`; the routes, parameters and response shapes stay the
same.

### Selecting the engine

| Variable | Meaning |
| --- | --- |
| `CROSSHOLD_ENGINE` | `placeholder` (default) or `generation` |
| `CROSSHOLD_RETRIEVE` | `module:function` of the retrieve function. Default: the stand-in in `engine/generation` |
| `CROSSHOLD_MODEL` | Answer model id. Default `stand-in`, which asks no model |
| `CROSSHOLD_ALLOW_API_CALLS=1` | Permit paid calls to that model. Needs `CROSSHOLD_MAX_USD` |
| `CROSSHOLD_MAX_USD` | Hard cap on what this server process may spend |

With `CROSSHOLD_ENGINE=generation` ([generation_engine.py](generation_engine.py)), `/ask` calls the retrieve function
and then answer generation ([engine/generation](../engine/generation/README.md)), and `/graph` returns the retrieval
result. `token_budget` is the context budget. A real model without `CROSSHOLD_ALLOW_API_CALLS=1` is served from saved
replies only; a question with no saved reply gets `model_unavailable`.

`placeholder` is decided per route. `/history` has no real implementation, so it stays placeholder under every
engine. `/ask` and `/graph` are marked placeholder whenever a stand-in retrieve function or the stand-in model is
involved, and their answer records then carry `"arm": "standin"`. `/health` lists `placeholder_routes`. The placeholder remains the default.

By default `PlaceholderEngine` answers. It takes the first passages of the corpus in id order, whatever the
question, so that the ids are real and open in `/evidence`. Its text starts with `[placeholder]`, every cost, time
and token count is 0, and its answer records carry `"arm": "placeholder"`, which is not an arm. Do not save its
output under `results/`.

### `POST /ask`

Body: `dataset` and `question` are required. `arm` (default `hybrid`) is one of the five arms in the contract;
`top_k` (default 10, 1 to 50); `token_budget` (default 6000); `question_id` (default `null`).

```json
{
  "dataset": "finmultihopqa",
  "placeholder": true,
  "notice": "Placeholder data: no engine is connected. ...",
  "request": {"dataset": "finmultihopqa", "question": "What links CVX and XOM?", "arm": "hybrid",
              "top_k": 10, "token_budget": 6000, "question_id": null},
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

## Proposed addition, awaiting Kamran's agreement: `data/<dataset>/questions.jsonl`

The answer record has no question text, and the only other source is the benchmark file, which also holds the
reference answers and so must not be read by this service. Without the text, `/compare` can name a question only by
its id.

The proposal is a new shared file per dataset, one JSON object per line, with exactly two fields:

```json
{"question_id": "qualitative_2hop_cross_company-00008", "question": "How does Chevron's ... ?"}
```

- For FinMultiHopQA it is written by `make questions` (`datasets/finmultihopqa/export_questions.py`), which reads only
  the `id` and `question` columns of the benchmark file and covers the 2,038 questions of the frozen slice. It is
  not committed, like the corpus. `make check` verifies it when it exists.
- The service takes `question_id` and `question` from each line and ignores any other field.
- It is used by `/compare` only. `/benchmarks` serves aggregate scores, which name no question, so it is unchanged.
  `/health` reports how many questions are available per dataset (`null` without the file).
- It is a new shared file, so it is not in [contracts/README.md](../contracts/README.md) and nothing depends on it:
  every route works without it. If Kamran agrees, the file belongs in the contract and Fin-RATE needs the same
  export.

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
7. The request defaults are `top_k` 10 and the provisional generation budget of 6,000 tokens.
8. `/ask` is a POST with a JSON body; every other route is a GET with query parameters.

### Mac quick tunnel for testing

Use a dedicated checkout in `~/crosshold-live/app` with its virtual environment.
Link its `data`, `.cache/vector` and `.cache/fastembed` directories to the corresponding
directories in `~/crosshold-live-data`. Keep the original graph under that bundle's
`graph/`. The launcher copies it to private state on first use. Set `CROSSHOLD_ENV_FILE`
to an existing private file containing `ANTHROPIC_API_KEY` (default `~/crosshold-live/.env`).
Never commit this file. Install cloudflared and run from the checkout:

```sh
.venv/bin/python infrastructure/live/mac.py start
.venv/bin/python infrastructure/live/mac.py status
.venv/bin/python infrastructure/live/mac.py stop
```

The supervisor runs caffeinate and one Uvicorn worker on loopback. It requires a random
Host override from cloudflared before accepting Cloudflare's client address. Direct
requests are refused. Keep the Mac awake and online. Quick tunnels are temporary and
have no uptime guarantee. After public health succeeds, the current URL appears in
`~/crosshold-live/live-endpoint.json`. Refresh the frontend endpoint when it changes.
Preserve `~/crosshold-live/state/ledger.json` across restarts. Rate counters are in memory.

A successful live Ask response includes `cached`. True means the model reply came from
disk, false means it was generated for this request. Cost and latency on a cache hit
include the original model call. Older servers may omit the flag.
