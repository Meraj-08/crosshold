# One engine, two benchmarks. DATASET is finmultihopqa or finrate.
DATASET ?= finmultihopqa
PY ?= python

.PHONY: freeze ingest eval eval-fresh

freeze:        ## rebuild the frozen slice and corpus for DATASET
	$(PY) datasets/$(DATASET)/freeze_slice.py data/$(DATASET)/test.parquet

.PHONY: setup
setup:
	uv sync
	infrastructure/hydradb.sh up finmultihopqa
	infrastructure/hydradb.sh up finrate

ingest:        ## build the vector index and the graph for DATASET (not written yet)
	@echo "ingest for $(DATASET): not implemented yet" && exit 1

eval:          ## rerun reported numbers from cached model calls (not written yet)
	@echo "eval for $(DATASET): not implemented yet" && exit 1

eval-fresh:    ## rerun reported numbers with no cache (not written yet)
	@echo "eval-fresh for $(DATASET): not implemented yet" && exit 1
