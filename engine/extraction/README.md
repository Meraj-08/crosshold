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

The real target refuses to run without `REAL_API=1`, and stops before any call that could take
spend past `MAX_USD`. Replies are cached in `.cache/extraction/<dataset>/<model>/` (with
`usage.jsonl`), so rerunning the same ids is free. Reports go to
`results/<dataset>/pilot/<model>/report.{md,json}`.

The in-memory store needs the `kuzu` package, which is not a project dependency; the make
targets add it with `uv run --with kuzu`.
