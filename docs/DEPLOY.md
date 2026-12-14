# Crosshold public demo on Vercel

In the Vercel dashboard reuse the project linked to Meraj-08/crosshold or import
the repository once. Set the production branch to `main`, Root Directory to
`frontend`, and framework to Vite. Set `VITE_DEMO_STATIC=1` for production
and any previews you want to share. Redeploy main after saving. The build
uses npm ci, npm run build and dist. No API URL or server is needed.

## Refresh and validate

From the repository root with Python 3.12+, uv and Node 24+ run

```sh
make demo-bundle
uv run python -m unittest backend.tests.test_demo
cd frontend
npm ci
node --test static-demo.test.mjs
VITE_DEMO_STATIC=1 npm run build
```

Commit both backend/demo.json and frontend/src/demo.json after checking
the README retrieval tables (1,948 and 360 questions) and supplementary
Fin-RATE aggregates (747). Unfinished arms are omitted. The 360-question subset includes accuracy from the unofficial
gpt-5.6-luna judge and recorded answer latency. Retrieval timings come
from latency_v2.json. The build scans dist for true placeholder flags, including
minified JavaScript. The four curated examples are separate from scoring.

Open the production URL signed out. Confirm Saved demo, watchlist examples,
graph links and SEC evidence. In History choose DIS, segments and 2023-01-01.
Only FY2022 was public then. Check both benchmark tabs and switch the dataset
to Fin-RATE. Confirm no console errors or backend requests.

## Optional API mode

Leave VITE_DEMO_STATIC unset, deploy render.yaml with CROSSHOLD_DEMO=1
and CROSSHOLD_ORIGINS set to the exact frontend origin. Set VITE_API_BASE
to the Render HTTPS origin without /api and rebuild the frontend.
Only saved questions are supported. Other asks return HTTP 422.

## Sources and reuse

[Domyn FinMultiHopQA](https://huggingface.co/datasets/domyn/FinMultiHopQA)
is [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
The bundle uses identifiers for traceability, original prompts and short
Crosshold summaries linked to SEC EDGAR. It excludes dataset passage text,
questions, reference answers and raw model responses. Energy IDs use the
dataset's 2024 file labels. Disney uses direct SEC filings for
[FY2022](https://www.sec.gov/Archives/edgar/data/1744489/000174448922000213/dis-20221001.htm)
and [FY2023](https://www.sec.gov/Archives/edgar/data/1744489/000174448923000216/dis-20230930.htm).
Only those dated filings support a definite public-as-of status.
Keep benchmark use noncommercial and review rights before expanding the export.
