# Extraction

Builds the graph for one dataset: a deterministic spine from metadata, then concepts
extracted from passage prose. The schema is in `engine/ontology/`.

| Module | Does |
| --- | --- |
| `prepare.py` | Header line, splitting rule (≤ 6,000 effective characters, pieces keep `passage_id`), prose view without tables |
| `spine.py` | Sector, Company, FiscalYear, Filing, Passage facts from metadata, no model |
| `extractor.py` | One model call per piece with prose, typed reply, deterministic conversion to SelfGraph facts |
| `budget.py` | Hard USD cap around the cached client |
| `llm.py` | Cached, token-counted Anthropic client (SelfGraph's LLMClient protocol) |
| `standin.py` | Offline stand-in model for dry runs and tests |
| `store.py` | HydraDB for the dataset (namespace = dataset), or embedded Kuzu |
| `pilot.py` | Runs spine + extraction on a file of passage ids and writes a report |

## Commands

```bash
make test-extraction                                         # offline tests
make pilot-dryrun IDS=<ids file> MAX_USD=2                   # stand-in model, in-memory graph, no network
make pilot IDS=<ids file> MAX_USD=3 REAL_API=1 MODEL=claude-sonnet-5-5   # real API, HydraDB; spends money
```

The real target requires `REAL_API=1`. Each uncached request reserves one input
token per UTF-8 byte of the system message, user message and serialized schema,
plus 1,000 overhead tokens and the full output limit (default 6,000). The
runner checks recorded spend plus all outstanding reservations against
`MAX_USD` before admitting a request. A failed call keeps its reservation
against the cap. Automatic SDK retries are disabled. This is a local estimate
using the prices in `llm.py`. Replies are cached in `.cache/extraction/<dataset>/<model>/` (with
`usage.jsonl`), so rerunning the same ids is free. Reports go to
`results/<dataset>/pilot/<model>/report.{md,json}`.

**Without an API key.** `CROSSHOLD_LLM_TRANSPORT=claude-code` sends each extraction request of a `--real-api` pilot
through headless Claude Code (`claude -p`, [claude_code.py](claude_code.py)) on the signed-in Claude subscription: same
model, prompt, output schema, cache and cap, no tools, no MCP servers, no settings. `ANTHROPIC_API_KEY` and
`ANTHROPIC_AUTH_TOKEN` are removed from its environment, so a key in the shell is never billed. The cap and the reports
then count list-price equivalents of the tokens, not charges; usage rows, saved replies and the pilot report carry
`"transport": "claude-code"`. It applies to extraction only: `llm.py` never reads the variable, and answer generation
(`engine.generation`, the backend) refuses to start with it set. Answers have their own switch,
`CROSSHOLD_ANSWER_TRANSPORT=claude-code` ([engine/generation/README.md](../generation/README.md)), with the transport in
their cache key; extraction's cache key is unchanged. Without Docker, write the graph to a local file:

```bash
CROSSHOLD_LLM_TRANSPORT=claude-code uv run python -m engine.extraction.pilot --dataset finmultihopqa --ids all \
  --max-usd 20 --real-api --model claude-sonnet-5-5 --concurrency 8 --store kuzu:.cache/graph/finmultihopqa-sub.kuzu
```

The whole FinMultiHopQA corpus measured about $18 at Sonnet list prices (a projection from the 50-passage pilot).

Stand-in runs default to in-memory Kuzu, installed by `uv sync` in the dev group.
An explicit HydraDB stand-in run requires a separate `--namespace dryrun-<name>`.

## Reading a pilot report

- `completion.extraction_complete` is true only when every piece is `extracted` or `no_prose`
  (under 200 characters of prose, so by rule no model call). `budget` (blocked by the cap),
  `refused` and `failed` pieces make the run incomplete; `completion.passages_incomplete` lists them.
- The runner writes both reports first, then exits 3 for an incomplete run (cap stop, refusal or
  failure) and 0 for a complete one. A fully cached replay is complete at any cap, including 0.
- `usage.real_spend_usd` and `usage.real_calls` are actual model spend. Stand-in runs report
  `simulated_calls` and `simulated_cost_usd` (stand-in tokens priced as `--model`, never spent).
- `projection_full_corpus` is an estimate; its `basis` says whether the tokens were real.
