# One engine, two benchmarks. DATASET is finmultihopqa or finrate.
DATASET ?= finmultihopqa
# Commands run in the project's uv environment (pyproject.toml, uv.lock). Override PY to use another Python.
PY ?= uv run python
PORT ?= 8000

.PHONY: freeze check questions answers score audit test test-generation serve test-backend ingest eval eval-fresh
.PHONY: pilot pilot-dryrun test-extraction graph-standin retrieve-offline test-retrieval

ifeq ($(DATASET),finrate)
# SUPPLEMENTARY. Isolate Python from downloaded files and local user site packages.
freeze check questions:
	$(PY) -I datasets/finrate/adapter.py $@
else
freeze:        ## rebuild the frozen slice and corpus for DATASET
	$(PY) datasets/$(DATASET)/freeze_slice.py data/$(DATASET)/test.parquet

check:         ## check the rebuilt corpus against the passage contract and the frozen manifest
	$(PY) datasets/$(DATASET)/check_corpus.py data/$(DATASET)/test.parquet

questions:     ## export question ids and text of the frozen slice to data/DATASET/questions.jsonl
	$(PY) datasets/$(DATASET)/export_questions.py data/$(DATASET)/test.parquet

endif

.PHONY: finrate-window-graph finrate-window-smoke
finrate-window-graph:  ## SUPPLEMENTARY Fin-RATE, local Kuzu with deterministic facts only
	$(MAKE) check DATASET=finrate
	@test ! -e .cache/graph/finrate-v1-standin.kuzu
	$(PY) -I -c 'import sys; sys.path.insert(0, "."); from engine.extraction.pilot import main; sys.exit(main())' \
		--dataset finrate --ids all --stand-in --max-usd 1000 --store kuzu:.cache/graph/finrate-v1-standin.kuzu \
		--out .cache/graph/finrate-v1-report

finrate-window-smoke:  ## SUPPLEMENTARY Fin-RATE, five offline arms on dev and held-out splits
	$(MAKE) check DATASET=finrate
	$(PY) -I evaluation/finrate/window_smoke.py

.PHONY: finrate-smoke
finrate-smoke:
	$(MAKE) check DATASET=finrate
	$(PY) -I evaluation/finrate/smoke.py

.PHONY: judge
judge:         ## offline by default, one split and one or more arms
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(PY) evaluation/$(DATASET)/judge.py --split $(SPLIT) $(ARMS) $(JUDGE_ARGS)

answers:       ## answer one split with one arm, offline by default: make answers SPLIT=dev ARM=standin
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(if $(ARM),,$(error ARM is required, for example ARM=standin))
	$(PY) -m engine.generation.run --dataset $(DATASET) --split $(SPLIT) --arm $(ARM) $(RUN_ARGS)

score:         ## score saved answers on one population: make score SPLIT=dev ARMS="vector hybrid"
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(PY) $(if $(filter finrate,$(DATASET)),-I) evaluation/$(DATASET)/score.py --split $(SPLIT) $(ARMS) $(SCORE_ARGS)

audit:         ## evaluator only: count year-label and duplicate-filing effects; check twins.json and question_tags.json
	$(PY) evaluation/$(DATASET)/label_audit.py

test:          ## unit tests for DATASET on synthetic data: the scorer, then the question export
	$(PY) $(if $(filter finrate,$(DATASET)),-I) -m unittest discover -s evaluation/$(DATASET)
	$(PY) $(if $(filter finrate,$(DATASET)),-I) -m unittest discover -s datasets/$(DATASET)

test-generation: ## tests of answer generation, with no network
	$(PY) -m unittest discover -s engine/generation -t .

serve:         ## run the backend API on http://127.0.0.1:$(PORT) (reloads on change)
	$(PY) -m uvicorn backend.app:app --reload --port $(PORT)

test-backend:  ## tests of the backend API
	$(PY) -m unittest discover -s backend -t .

.PHONY: setup
setup:
	uv sync
	infrastructure/hydradb.sh up finmultihopqa
	infrastructure/hydradb.sh up finrate

# Ingest and evaluation. Offline unless REAL_API=1 is given together with MAX_USD, a hard cap in dollars.
REAL := $(if $(filter 1,$(REAL_API)),--real-api,) $(if $(MAX_USD),--max-usd $(MAX_USD),)

ingest:        ## build the graph (and the vector index when it exists) for DATASET, with a manifest. Stand-in model unless REAL_API=1 MAX_USD=N
	$(PY) -m engine.ingest --dataset $(DATASET) $(REAL) $(INGEST_ARGS)

REPLAY_PY ?= python3
eval:          ## recompute scores, no API call: from saved responses, or (no saved runs, or ROWS=1) replay the committed per-question rows
	@if [ "$(DATASET)" = finmultihopqa ] && { [ -n "$(ROWS)" ] || ! ls results/$(DATASET)/*/answers.jsonl >/dev/null 2>&1; }; then \
		echo "Replaying the committed rows in results/$(DATASET)/rows_v2 (standard library only: no data/, keys, network or model)"; \
		$(REPLAY_PY) evaluation/$(DATASET)/replay_rows.py --check $(REPLAY_ARGS); \
	else \
		$(PY) -m evaluation.$(DATASET).evaluate $(if $(SPLIT),--split $(SPLIT),) $(if $(ARMS),--arms $(ARMS),) \
			$(if $(JUDGE_MODEL),--judge-model $(JUDGE_MODEL),) $(EVAL_ARGS); \
	fi

eval-fresh:    ## make every response again with an empty cache. Real models need REAL_API=1 MAX_USD=N and SPEND MONEY
	$(PY) -m evaluation.$(DATASET).evaluate --fresh $(REAL) $(if $(SPLIT),--split $(SPLIT),) $(if $(ARMS),--arms $(ARMS),) \
		$(if $(JUDGE_MODEL),--judge-model $(JUDGE_MODEL),) $(EVAL_ARGS)

.PHONY: test-engine test-offline
test-engine:   ## tests for run manifests and ingest (offline)
	$(PY) -m unittest discover -s engine/tests -t .

test-offline:  ## every offline test suite, then the offline chain
	$(MAKE) test test-generation test-backend test-engine test-extraction test-retrieval test-vector test-offline-chain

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
	@test ! -e "$(STANDIN_GRAPH)" || { echo "Graph exists. Choose a new STANDIN_GRAPH path."; exit 2; }
	uv run python -m engine.extraction.pilot --dataset $(DATASET) --ids all --max-usd 1000 \
		--model $(MODEL) --stand-in --store kuzu:$(STANDIN_GRAPH) --out .cache/graph/$(DATASET)-standin-report

retrieve-offline: ## all three arms on the 90 tuning questions over STANDIN_GRAPH (pipeline check, not results)
	uv run python -m engine.hybrid.offline --dataset $(DATASET) --store kuzu:$(STANDIN_GRAPH)

GRID_STORE ?= kuzu:$(STANDIN_GRAPH)
.PHONY: hybrid-grid
hybrid-grid:   ## dev-only fusion grid vs the vector list alone: make hybrid-grid GRID_STORE=kuzu:<graph> GRID_ARGS='--namespace <ns>'
	$(PY) -m engine.hybrid.grid --dataset $(DATASET) --store $(GRID_STORE) $(GRID_ARGS)

test-retrieval: ## tests for engine/graph and engine/hybrid (offline)
	uv run --with pytest python -m pytest engine/graph engine/hybrid -q

.PHONY: vector-index test-vector
vector-index:  ## build the dense + BM25 index for DATASET with a local embedding model (no API call, no spend)
	$(PY) -c "from engine.vector import build; build('$(DATASET)')"

test-vector:   ## tests for engine/vector and engine/reranker (offline, fake embedder)
	uv run --with pytest python -m pytest engine/vector -q

.PHONY: ui ui-build
ui:            ## the analyst interface on http://localhost:5173 (needs the API: make serve)
	cd frontend && npm install --no-audit --no-fund && npm run dev

ui-build:      ## type-check and bundle the interface into frontend/dist
	cd frontend && npm install --no-audit --no-fund && npm run build

.PHONY: test-offline-chain
test-offline-chain:  ## dev-only, temporary Kuzu graph. FULL=1 uses the full local corpus.
	env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u OPENAI_API_KEY UV_OFFLINE=1 $(PY) -m evaluation.finmultihopqa.offline_chain $(if $(filter 1,$(FULL)),--full,)

.PHONY: demo-bundle
demo-bundle:  ## Rebuild saved demo with optional SCORES=results/finmultihopqa/scores_v2_test_judged.json
	python3 -m backend.export_demo $(SCORES)
