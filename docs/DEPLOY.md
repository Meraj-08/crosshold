# Crosshold public backup

Use only if the team chooses this backup. Budget 15 minutes with existing
GitHub, Render and Vercel access. Provider queues and cold starts can take longer.
Use the same reviewed revision for both services. No keys, HydraDB, model,
dataset download or persistent disk are needed.

## Minutes 0–3 · Check the snapshot

Run these from the repository root with Python 3.12+, uv and Node 22.12+.

```sh
uv run python -m unittest backend.tests.test_demo
cd frontend && npm ci && npm run build
```

The checked-in snapshot works before the official run. Ask offers four
editorial examples. Benchmarks shows the saved answers and indicates when
scores are pending. These questions and paths are hand curated, separate
from the scored benchmark population. They do not measure model performance.

## Minutes 3–7 · Start the API

1. In Render choose New → Blueprint, select the reviewed Crosshold branch and
   root [render.yaml](../render.yaml). Check the service name is available.
   The [Blueprint](https://render.com/docs/blueprint-spec) builds the root Dockerfile.
2. Keep `CROSSHOLD_DEMO=1`. Enter the exact frontend origin for
   `CROSSHOLD_ORIGINS`, e.g. `https://crosshold-demo.vercel.app`. If the hostname
   changes, update this value in Render and restart. Multiple trusted origins
   can be comma separated. Omit paths and wildcards. Localhost is also allowed.
3. Apply the Blueprint. Render supplies `PORT`. Copy the actual HTTPS service
   URL. Open `/health` and require engine name `demo`, placeholder false and
   four FinMultiHopQA questions. Stop if any check fails.

## Minutes 7–12 · Build the site

1. In Vercel import the same repository and revision. Set Root Directory to
   `frontend`. Confirm Vite, `npm ci`, `npm run build` and output `dist`
   from [vercel.json](../frontend/vercel.json) using the
   [project settings](https://vercel.com/docs/project-configuration/vercel-json).
2. Set production `VITE_API_BASE` to the Render HTTPS origin, e.g.
   `https://crosshold-demo.onrender.com`, with **no /api**. This public
   build-time value requires rebuilding if changed. Never put secrets in Vite.
3. Deploy the chosen revision to production. Verify its final origin against
   Render CORS. For a browser-only failure, inspect the OPTIONS request to
   /ask and correct the origin. A preview URL may differ from production.

## Minutes 12–15 · Verify anonymously

Open the production URL signed out. Require **Saved demo**. Click Pascagoula,
open both citations and a graph edge. Check Alba and Stabroek, then Disney
History with topic segments and date 2023-01-01. Only FY2022 was public then.
Check Benchmarks and open a saved answer. An arbitrary POST /ask must return
422 with code saved_only. If a check fails, withhold the URL and restore the
last verified revision. Keep the API warm by opening it before presenting.

## Refresh after scoring

From the repository root, select the actual complete scorer JSON explicitly.

```sh
make demo-bundle SCORES=results/finmultihopqa/scores_test.json
uv run python -m unittest backend.tests.test_demo
git diff -- backend/demo.json
```

Review the split, population, judge and aggregate metrics before committing
only the updated bundle. Running without SCORES restores the four examples
and clears scores. The export excludes answer file paths, individual judge
records, breakdowns and paired tests. It never substitutes benchmark outputs
for differently worded editorial questions. Update cases in
`backend/export_demo.py` if their facts change. Render auto-deploy is off,
so select the new reviewed revision manually for a refresh.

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
