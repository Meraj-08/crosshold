# Crosshold frontend

The analyst interface. React, TypeScript and Vite; it reads everything from the backend API
([backend/README.md](../backend/README.md)) and holds no data of its own.

## Run

```bash
make serve                       # the API on http://127.0.0.1:8000 (repository root)
cd frontend && npm install
npm run dev                      # http://localhost:5173
```

In development `/api/*` is proxied to the API, so the page and the API share an origin. `CROSSHOLD_API=http://host:port npm run dev`
points the proxy elsewhere; `VITE_API_BASE` sets the API base for a production build (`npm run build`, output in `dist/`).

The API serves placeholder answers until an engine is connected. To answer with a real retrieve function, start it with, for example:

```bash
CROSSHOLD_ENGINE=generation CROSSHOLD_RETRIEVE=engine.hybrid.vector_arms:vector_filtered make serve
```

For the full demo, where each system chip on the Watchlist runs its own retriever over the extracted graph and a real model
writes the answer through the Anthropic API (credentials from `ant auth login` or `ANTHROPIC_API_KEY`):

```bash
CROSSHOLD_ENGINE=generation CROSSHOLD_ARMS=contract CROSSHOLD_HISTORY=vector \
CROSSHOLD_RETRIEVE=engine.hybrid.vector_arms:vector_filtered \
CROSSHOLD_STORE=kuzu:$PWD/.cache/graph/finmultihopqa-sub.kuzu \
CROSSHOLD_MODEL=claude-sonnet-5-5 CROSSHOLD_ALLOW_API_CALLS=1 CROSSHOLD_MAX_USD=5 \
make serve
```

`CROSSHOLD_LLM_TRANSPORT=claude-code` is for extraction only; the answer model refuses it. To answer through `claude -p`
on the subscription instead of the API, set `CROSSHOLD_ANSWER_TRANSPORT=claude-code`; every arm then answers that way,
and `/health` shows the transport. `CROSSHOLD_ARMS=contract` loads all five contract arms; without it every request uses `CROSSHOLD_RETRIEVE` and the page
says so under the question box. Answers are cached, so asking the same question again is instant and free.

## Views

| View | Route | What it shows | API |
| --- | --- | --- | --- |
| Watchlist | `#/ask` | Pick companies and a system, ask across them, optionally side by side with a second system. The answer with numbered source chips, the relationship paths it followed (hover an edge to light up its passages, click to read) and evidence cards, cited first. Companies the paths touch light up in the watchlist. Starts from demo questions and benchmark questions that name a watchlist company; every answer has a shareable link. `/` focuses the box, ⌘↵ asks. | `/companies`, `/questions`, `/ask` |
| History | `#/history` | One company's disclosures on a topic by fiscal period, and which filings were public on a chosen date. | `/history` |
| Benchmarks | `#/benchmarks` | Every saved scorer result: headline metrics with 95% intervals, retrieval errors by cause, paired head-to-head with per-question wins, ties and losses, breakdowns by question type, hop count, topology, sector and label status; then any one question with every system's answer, evidence and paths side by side. | `/benchmarks`, `/questions`, `/compare` |

Every passage id opens the source drawer: the original passage, unchanged, its filing reference, with the question's words marked.
Responses the API marks `placeholder` carry a visible notice. The engine badge in the top bar says which engine the API is running.

## Checks

```bash
npm run build      # type-check and bundle
npm run lint
```
