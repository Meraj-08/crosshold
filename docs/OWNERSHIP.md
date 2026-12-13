# Who owns what

One repository, one engine, two benchmarks.

| Area | Path | Owner |
| --- | --- | --- |
| FinMultiHopQA: slice, ingest, run, results | `datasets/finmultihopqa/`, `evaluation/finmultihopqa/`, `results/finmultihopqa/` | Meraj |
| Fin-RATE: slice, ingest, run, results | `datasets/finrate/`, `evaluation/finrate/`, `results/finrate/` | Kamran |
| HydraDB setup, SelfGraph extraction | `infrastructure/`, `engine/extraction/` | Meraj |
| Graph retrieval, hybrid, answer generation | `engine/graph/`, `engine/hybrid/`, `engine/generation/` | Meraj |
| Vector search, keyword search, filter, reranker | `engine/vector/`, `engine/reranker/` | Kamran |
| Evaluation runner and shared metrics | `evaluation/runner/`, `evaluation/metrics/` | Kamran |
| Backend API | `backend/` | Meraj |
| Frontend and benchmark explorer | `frontend/` | Kamran |
| Graph schema, contracts, docs | `engine/ontology/`, `contracts/`, `docs/` | Both |
| README, buyer and pricing research | `README.md` | Meraj |
| Demo recording and deploy | | Kamran |

Final say: Meraj on graph design and FinMultiHopQA method; Kamran on the vector baseline, Fin-RATE method and
product design; both on evaluation fairness and what is submitted.

## Checkpoints (hours from the start of the build)

| Hour | Check | If it fails |
| --- | --- | --- |
| 2 | Both datasets produce passages in the contract format | Fix before anything else |
| 6 | Graph and vector retrieval both work on 50 passages; ingest time and cost measured | Cut corpus size |
| 10 | First graph-versus-filtered-vector numbers on both tuning sets | Narrow the claim, or diagnose retrieval |
| 18 | Both benchmarks still fit the time and budget | Fin-RATE becomes supplementary or is dropped |
| 26 | Both reported runs done | Report what exists |

If Kamran is overloaded, the evaluation runner and metrics move to Meraj first. The frontend is protected:
the second benchmark is cut before the product is.

## Working rules

- Each owner pushes to their own paths. Changes to someone else's path go through a pull request.
- Each dataset uses its own HydraDB data directory and its own `data/<dataset>/` and `results/<dataset>/`.
- Fin-RATE picks its companies first and takes every question they cover; it does not sample questions and build the corpus around them.
