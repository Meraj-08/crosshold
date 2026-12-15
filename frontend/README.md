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

For the full demo, where each search system in Research runs its own retriever over the extracted graph and a real model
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
shows the default search system in settings. Answers are cached, so asking the same question again is instant and free.

## Views

| View | Route | What it shows | API |
| --- | --- | --- | --- |
| Research | `#/ask` | Draft a question, compare systems and open the supporting passages from the citations or graph. Browse questions searches the full dataset and offers shortcuts for watched companies. | `/companies`, `/questions`, `/ask` |
| Filing history | `#/history` | Compare a company’s disclosures by period. Fin-RATE also marks which filings were public on a chosen date. | `/history` |
| Benchmarks | `#/benchmarks` | Every saved scorer result: headline metrics with 95% intervals, retrieval errors by cause, paired head-to-head with per-question wins, ties and losses, breakdowns by question type, hop count, topology, sector and label status; then any one question with every system's answer, evidence and paths side by side. | `/benchmarks`, `/questions`, `/compare` |

Each dataset has a separate watchlist. **Add to question** inserts the selected names into the editable text.
The API uses that text for retrieval. The watchlist itself does not restrict the corpus.
Press `/` to focus the question and Cmd/Ctrl + Enter to submit. Suggestions fill the draft without calling the model.
Shared links include the question, dataset, systems, passage limit and token budget. Opening one runs the query again.
Select a citation to read the original passage with its filing reference and matching words highlighted.
Responses the API marks `placeholder` carry a visible notice. The engine badge in the top bar shows the connection status. Hover over it for engine details.

## Checks

```bash
npm run build      # type-check and bundle
npm run lint
```

## Ask modes and endpoint rotation

Build with `VITE_DEMO_STATIC=1 npm run build` or run `VITE_DEMO_STATIC=1 npm run dev`.
The four curated Crosshold examples are bundled in `src/demo.json` and need no server.
On the Research page, FinMultiHopQA also checks `/live-endpoint.json` and the
temporary HTTPS endpoint's `/health` (three seconds per request). The live form
appears only when the service reports live mode, ready and budget available.
A refused, timed-out or failed request returns the page to recorded examples.
Refresh to recheck availability. New questions require a working service or
the local generation setup in [Run](#run).

The live form sends only `{"question":"…"}` to `POST /ask`. On successful responses,
`cached: false` means generated live and `cached: true` means a cached model reply.
Absent metadata leaves the source unknown. Recorded answers always stay labeled.

### Handoff for Kamran

1. Get the current public URL from the operator after each tunnel rotation. On
   the serving Mac, `~/crosshold-live/run.sh status` and
   `~/crosshold-live/live-endpoint.json` show it after public health succeeds.
   Local Vite reads that file when available.
2. Verify HTTPS `/health` returns `mode: "live"`, `ready: true`, `arm: "hybrid"`
   and `dataset: "finmultihopqa"`. Check CORS for the intended site origin.
   Update only `frontend/public/live-endpoint.json` with the public `api` URL
   and `updated` Unix timestamp. Use `{}` to disable live discovery.
   Never copy credentials, logs, the origin Host override or the ledger.
3. Run `node --test liveApi.test.mjs` and the static build from `frontend/`.
   Review the frontend preview, then release the updated static file through
   the normal deployment workflow. Already deployed builds retain their previous
   URL until updated. Reload Research and confirm the live form and saved examples.
   With the endpoint offline, confirm only recorded answers are offered.
