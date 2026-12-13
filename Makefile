# One engine, two benchmarks. DATASET is finmultihopqa or finrate.
DATASET ?= finmultihopqa
# Commands run in the project's uv environment (pyproject.toml, uv.lock). Override PY to use another Python.
PY ?= uv run python
PORT ?= 8000

.PHONY: freeze check questions score test serve test-backend ingest eval eval-fresh

freeze:        ## rebuild the frozen slice and corpus for DATASET
	$(PY) datasets/$(DATASET)/freeze_slice.py data/$(DATASET)/test.parquet

check:         ## check the rebuilt corpus against the passage contract and the frozen manifest
	$(PY) datasets/$(DATASET)/check_corpus.py data/$(DATASET)/test.parquet

questions:     ## export question ids and text of the frozen slice to data/DATASET/questions.jsonl
	$(PY) datasets/$(DATASET)/export_questions.py data/$(DATASET)/test.parquet

.PHONY: judge
judge:         ## offline by default, one split and one or more arms
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(PY) evaluation/$(DATASET)/judge.py --split $(SPLIT) $(ARMS) $(JUDGE_ARGS)

score:         ## score saved answers on one population: make score SPLIT=dev ARMS="vector hybrid"
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(PY) evaluation/$(DATASET)/score.py --split $(SPLIT) $(ARMS) $(SCORE_ARGS)

test:          ## unit tests for DATASET on synthetic data: the scorer, then the question export
	$(PY) -m unittest discover -s evaluation/$(DATASET)
	$(PY) -m unittest discover -s datasets/$(DATASET)

serve:         ## run the backend API on http://127.0.0.1:$(PORT) (reloads on change)
	$(PY) -m uvicorn backend.app:app --reload --port $(PORT)

test-backend:  ## tests of the backend API
	$(PY) -m unittest discover -s backend -t .

ingest:        ## build the vector index and the graph for DATASET (not written yet)
	@echo "ingest for $(DATASET): not implemented yet" && exit 1

eval:          ## rerun reported numbers from cached model calls (not written yet)
	@echo "eval for $(DATASET): not implemented yet" && exit 1

eval-fresh:    ## rerun reported numbers with no cache (not written yet)
	@echo "eval-fresh for $(DATASET): not implemented yet" && exit 1
