# One engine, two benchmarks. DATASET is finmultihopqa or finrate.
DATASET ?= finmultihopqa
PY ?= python

.PHONY: freeze ingest eval eval-fresh pilot pilot-dryrun test-extraction graph-standin retrieve-offline test-retrieval

freeze:        ## rebuild the frozen slice and corpus for DATASET
	$(PY) datasets/$(DATASET)/freeze_slice.py data/$(DATASET)/test.parquet

ingest:        ## build the vector index and the graph for DATASET (not written yet)
	@echo "ingest for $(DATASET): not implemented yet" && exit 1

eval:          ## rerun reported numbers from cached model calls (not written yet)
	@echo "eval for $(DATASET): not implemented yet" && exit 1

eval-fresh:    ## rerun reported numbers with no cache (not written yet)
	@echo "eval-fresh for $(DATASET): not implemented yet" && exit 1

# Extraction pilot (engine/extraction/pilot.py). IDS is a file of passage ids; MAX_USD is a hard cap.
MODEL ?= claude-sonnet-5-5
MAX_USD ?=
IDS ?=

pilot-dryrun:  ## extraction pilot with the offline stand-in model and an in-memory graph; no network
	@test -n "$(IDS)" -a -n "$(MAX_USD)" || { echo "usage: make pilot-dryrun IDS=<ids file> MAX_USD=<cap>"; exit 2; }
	uv run python -m engine.extraction.pilot --dataset $(DATASET) --ids "$(IDS)" \
		--max-usd $(MAX_USD) --model $(MODEL) --stand-in --store memory

pilot:         ## REAL extraction pilot: calls the model API (needs REAL_API=1) and writes to HydraDB
	@test -n "$(IDS)" -a -n "$(MAX_USD)" || { echo "usage: make pilot IDS=<ids file> MAX_USD=<cap> REAL_API=1"; exit 2; }
	uv run python -m engine.extraction.pilot --dataset $(DATASET) --ids "$(IDS)" \
		--max-usd $(MAX_USD) --model $(MODEL) --store hydradb $(if $(filter 1,$(REAL_API)),--real-api,)

test-extraction: ## tests for engine/extraction and engine/ontology (offline)
	uv run --with pytest python -m pytest engine/extraction engine/ontology -q

# Graph retrieval (engine/graph, engine/hybrid). Offline: stand-in graph and lexical stand-in vector.
STANDIN_GRAPH ?= .cache/graph/$(DATASET)-standin.kuzu

graph-standin: ## build a stand-in graph of the whole corpus (stand-in model, no network) in STANDIN_GRAPH
	rm -rf "$(STANDIN_GRAPH)"
	uv run python -m engine.extraction.pilot --dataset $(DATASET) --ids all --max-usd 1000 \
		--model $(MODEL) --stand-in --store kuzu:$(STANDIN_GRAPH) --out .cache/graph/$(DATASET)-standin-report

retrieve-offline: ## all three arms on the 90 tuning questions over STANDIN_GRAPH (pipeline check, not results)
	uv run python -m engine.hybrid.offline --dataset $(DATASET) --store kuzu:$(STANDIN_GRAPH)

test-retrieval: ## tests for engine/graph and engine/hybrid (offline)
	uv run --with pytest python -m pytest engine/graph engine/hybrid -q
