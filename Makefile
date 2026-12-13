# One engine, two benchmarks. DATASET is finmultihopqa or finrate.
DATASET ?= finmultihopqa
PY ?= python

.PHONY: freeze check score test ingest eval eval-fresh

freeze:        ## rebuild the frozen slice and corpus for DATASET
	$(PY) datasets/$(DATASET)/freeze_slice.py data/$(DATASET)/test.parquet

check:         ## check the rebuilt corpus against the passage contract and the frozen manifest
	$(PY) datasets/$(DATASET)/check_corpus.py data/$(DATASET)/test.parquet

score:         ## score saved answers on one population: make score SPLIT=dev ARMS="vector hybrid"
	$(if $(SPLIT),,$(error SPLIT is required: dev, retrieval or test))
	$(PY) evaluation/$(DATASET)/score.py --split $(SPLIT) $(ARMS) $(SCORE_ARGS)

test:          ## unit tests of the scorer for DATASET, on synthetic answers
	$(PY) -m unittest discover -s evaluation/$(DATASET)

ingest:        ## build the vector index and the graph for DATASET (not written yet)
	@echo "ingest for $(DATASET): not implemented yet" && exit 1

eval:          ## rerun reported numbers from cached model calls (not written yet)
	@echo "eval for $(DATASET): not implemented yet" && exit 1

eval-fresh:    ## rerun reported numbers with no cache (not written yet)
	@echo "eval-fresh for $(DATASET): not implemented yet" && exit 1
