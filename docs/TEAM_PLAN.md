# Crosshold team plan

**Meraj owns FinMultiHopQA and graph retrieval. Kamran owns Fin-RATE, vector retrieval and the frontend.** Both run their own benchmark against the same engine commit and review each other’s results.

Crosshold helps financial analysts discover what connects companies on a watchlist and trace how disclosures change over time. Every answer should show the supporting passages and the relationships used to find them.

## 1. First meeting

Spend 30–45 minutes agreeing on the following before implementation.

- [ ] Confirm the submission deadline, team rules and the person who will submit.
- [ ] Agree on an API budget and a compute environment for each run. Benchmark ownership is independent of where the jobs run.
- [ ] Confirm whether the organizers accept the proposed answer sample, the Fin-RATE evaluation protocol and the intended benchmark use. Check dataset licenses separately.
- [ ] Approve the passage, retrieval and answer formats below. Exchange one example from each dataset.
- [ ] Choose who makes the final scope decision at hour 14 if the team disagrees.
- [ ] Agree on the minimum demo and reserve time for a clean rerun.

## 2. Ownership

| Workstream | Meraj | Kamran |
| --- | --- | --- |
| Dataset | FinMultiHopQA adapter, frozen IDs and passage corpus | Fin-RATE adapter, eligibility, corpus sizing and frozen IDs |
| Execution | Run FinMultiHopQA ingestion and evaluation | Run Fin-RATE ingestion and evaluation |
| Shared infrastructure | HydraDB, SelfGraph, persistence and isolated dataset storage | Vector index, BM25, metadata filters and reranker |
| Retrieval | Graph traversal, evidence paths and hybrid fusion | Vector baselines, company and year resolution, token budget enforcement |
| Shared evaluation | Review fairness and implement FinMultiHopQA scoring | Build runner, shared metrics and Fin-RATE scoring |
| Product | Answer generation, backend API and results export | Watchlist, graph, temporal comparison and benchmark explorer |
| Commercial case | Buyer interviews, alternatives, pricing hypothesis and pitch | Translate analyst workflow into the demo and test usability |
| Submission | Technical README, reproduction checks and demo script | Recording, screenshots, deployment and presentation |

**Shared decisions** include the financial schema, evaluation rules, budget, demo evidence and final claims. Review changes to shared interfaces together. Each owner maintains their own dataset manifests and results.

**Workload rule:** If Fin-RATE or the frontend starts slipping, Meraj takes over the shared evaluation runner and metrics first. Preserve Kamran’s time for the analyst experience.

## 3. Two benchmark runs

| Decision | Meraj · FinMultiHopQA | Kamran · Fin-RATE |
| --- | --- | --- |
| Role | Primary submission benchmark | Independent second benchmark, subject to eligibility and feasibility |
| Question | Does traversal recover an entire chain of evidence? | Does structured retrieval reduce wrong-company and wrong-year answers? |
| Proposed scope | Eight companies, 24 filings and 2,143 benchmark passages | Start with a size estimate for 300 questions per task, up to 900 total |
| Development | 90 reserved questions | Define separate development examples before tuning |
| Evaluation | Retrieval on 1,948 held-out questions. Proposed answer sample of 360 | EC-QA for peers, LT-QA for trends and DR-QA as a single-document control |
| First check | Time extraction on 50 representative passages | Measure document count, tokens, table quality, cost and runtime before full ingestion |

### Meraj’s benchmark safeguards

The organizer accepted a diverse eight-company cut in principle for cost reasons. The question asked about reporting every covered question. A 360-answer sample still needs explicit clarification. Prefer scoring answers on all 1,948 held-out questions if feasible. Otherwise disclose both evaluation populations and the sampling rule.

- Publish the selection script, seed, question IDs, corpus checksums and distributions by sector, year, question type, hop count and topology.
- Explain that the corpus consists of benchmark-provided passages. Report the limits this places on claims about searching complete filings.
- Keep gold paths, reference answers and question-to-passage mappings inside the evaluator. Never use them to route a query.
- Check that table normalization preserves headers, units and source references. Give all arms identical normalized text.

### Kamran’s benchmark safeguards

The published Fin-RATE files separate three tasks. Confirm whether they meet the official test-split requirement. If eligibility remains unclear, label these results supplementary.

- Choose the corpus by a documented rule before evaluating. Include realistic distractors and avoid giving the retriever the answer documents for each question.
- Preserve original section IDs and distinguish the financial period from the filing publication date.
- Record the actual corpus size, projected cost and throughput before committing to the full sample.
- Use the same engine as Meraj. Keep dataset-specific changes inside the adapter or grader.

## 4. Shared contracts

Both adapters emit the same passage structure. The authoritative version of these formats is [contracts/README.md](../contracts/README.md); the examples below illustrate them and contain no measured results.

### Passage

```json
{
  "passage_id": "DIS_2023_001",
  "dataset": "finmultihopqa",
  "company": "DIS",
  "fiscal_year": 2023,
  "filing_type": "10-K",
  "filing_date": null,
  "section": "Business Segments",
  "text": "Original financial passage...",
  "source_url": null
}
```

### Retrieval

```python
retrieve(question, dataset, top_k, token_budget)
```

```json
{
  "passage_ids": [],
  "passages": [],
  "graph_paths": [],
  "retrieval_ms": 0,
  "tokens": 0
}
```

Each graph path is an ordered list of hops. Each hop records the source node, relationship, target node and supporting passage IDs. Preserve the original filing reference behind each citation.

### Answer

```json
{
  "question_id": "q_001",
  "dataset": "finmultihopqa",
  "arm": "hybrid",
  "answer": "",
  "explanation": "",
  "citations": [],
  "graph_paths": [],
  "cost_usd": 0,
  "latency_ms": 0,
  "input_tokens": 0,
  "output_tokens": 0
}
```

Score the answer field. Evaluate citations separately. The frontend reads the complete response. Kamran can start with fixtures matching this contract while Meraj develops the API.

### Backend endpoints

| Endpoint | Purpose |
| --- | --- |
| `/ask` | Answer a question and return evidence |
| `/companies` | List available companies |
| `/graph` | Show the relationship path |
| `/evidence` | Retrieve the original supporting passage |
| `/history` | Compare disclosures by fiscal period and publication date |
| `/benchmarks` | Read saved evaluation results |
| `/compare` | Inspect multiple systems on one question |

## 5. Fair evaluation

Run these five configurations on both datasets where feasible. Freeze the participating arms before the official run.

| Arm | What it measures |
| --- | --- |
| Dense vector RAG | Required baseline |
| Filtered vector plus BM25 and reranking | Whether company and year filtering alone solves the task |
| Stock SelfGraph | Framework performance before customization |
| Crosshold hybrid | Graph traversal combined with vector retrieval |
| Crosshold without traversal | Contribution of the graph walk while retaining the same extracted facts |

Within each benchmark, keep the source text, model, answer prompt, context token budget, calculation tools and grader identical across arms. Apply the same metadata to each system. Record any unavoidable differences.

Report strict answer accuracy, Recall@10, complete-chain recall where gold evidence permits, MRR, cost per question and median and p95 latency. Separate ingestion cost from answer cost and also show amortized totals. Report paired confidence intervals and failures by question type. Distinguish wrong company, wrong year, missing evidence, incompatible definitions and calculation errors.

Keep scores separate across benchmarks. Report ties and losses. If using one judge instead of a paper’s ensemble, explain why absolute scores cannot be compared directly with the paper.

## 6. Repository layout

```text
crosshold/
├── contracts/                 Shared formats and fixtures
├── engine/
│   ├── ontology/              Shared
│   ├── graph/                 Meraj
│   ├── extraction/            Meraj
│   ├── hybrid/                Meraj
│   ├── generation/            Meraj
│   ├── vector/                Kamran
│   └── reranker/              Kamran
├── datasets/
│   ├── finmultihopqa/         Meraj
│   └── finrate/               Kamran
├── evaluation/
│   ├── runner/                Kamran
│   ├── metrics/               Kamran
│   ├── finmultihopqa/         Meraj
│   └── finrate/               Kamran
├── backend/                   Meraj
├── frontend/                  Kamran
├── infrastructure/            Meraj
├── results/
│   ├── finmultihopqa/         Meraj
│   └── finrate/               Kamran
├── docs/
├── docker-compose.yml
├── Makefile
└── README.md
```

Use separate graph namespaces, indexes, cache keys and result directories for each dataset. Pin software versions and record the engine commit, prompts, model identifiers, input checksums and evaluation settings in each run manifest.

### Planned commands

```bash
make setup
make ingest DATASET=finmultihopqa
make ingest DATASET=finrate
make eval DATASET=finmultihopqa
make eval DATASET=finrate
make eval
make eval-fresh
```

These are implementation targets. The default evaluation should recompute reported metrics from saved model responses. Fresh mode should regenerate the responses. Show original measured costs and timings separately from cached replay time. Document credentials and expected spend for a fresh run.

## 7. Execution timeline

Hours are relative to the start of development. The plan assumes 36 productive hours. Adjust against the confirmed deadline and pilot throughput.

| Hours | Meraj | Kamran | Exit condition |
| --- | --- | --- | --- |
| 0–2 | Start HydraDB and SelfGraph, prepare primary adapter | Size Fin-RATE, prepare adapter and vector index | Both datasets emit compatible passages |
| 2–6 | Extract 50 passages, inspect paths and measure costs | Build vector baselines, reranking and evaluation runner | Both retrieval paths work on small samples |
| 6–10 | Integrate retrieval, answer generation and API | Run Fin-RATE development checks, start UI with fixtures | First paired development results |
| 10–18 | Primary ingestion, error analysis and buyer research | Secondary ingestion if feasible, evidence and history views | Hour 14 scope decision, then freeze configuration |
| 18–26 | Run primary evaluation and export results | Run second evaluation and integrate dashboard | Both owners verify their outputs against the same commit |
| 26–36 | Clean reproduction, documentation and pitch | UI polish, deployment and recording | Submission package ready with time reserved for upload |

### Hour 14 decision

- **Both runs are viable.** Continue with the shared engine if each owner has a working pilot, known cost and completion estimate.
- **Fin-RATE is too slow or expensive.** Reduce scope before the final freeze or defer it. Protect the primary evaluation and working demo.
- **Graph retrieval ties or loses on development questions.** Inspect failures against the filtered baseline. Test whether traversal contributes beyond flat extracted facts.
- **Eligibility remains unclear.** Label affected results supplementary and resolve the primary evaluation plan before spending the full budget.
- **Official runs have started.** Freeze the engine and avoid tuning on scored questions. Preserve unsuccessful results and document any reruns.

## 8. Demo and submission

1. **Watchlist.** Show one verified cross-company link and its source passages. Distinguish shared terminology from an actual financial dependency.
2. **Historical view.** Verify the Disney segment change against the filings. Show what was public on a selected date and how later reports presented the same period.
3. **Benchmark explorer.** Let judges inspect graph wins, vector wins, ties and failures. Include retrieval paths, citations, costs and latency.
4. **Commercial case.** Name the analyst, the task and the current alternative. Separate measured time savings and buyer feedback from pricing hypotheses.

### Final checklist

- [ ] Each reported run has a manifest, frozen IDs, complete metrics and documented caveats.
- [ ] Both teammates can reproduce the results from a clean checkout.
- [ ] Demo evidence links open the correct passages.
- [ ] The README explains the graph contribution, controls and failure cases.
- [ ] The submission owner has confirmed the deadline, links and required files.
- [ ] Optional article and OSS contribution follow the core submission work.

## 9. Working rules

### Who has the final say

| Decision | Final say |
| --- | --- |
| Graph design and FinMultiHopQA method | Meraj |
| Vector baseline, Fin-RATE method and product design | Kamran |
| Evaluation fairness and what is submitted | Both |

### Changing code

- Each owner pushes to their own paths.
- A change to someone else's path goes through a pull request.

### Fin-RATE corpus rule

Pick the companies first and take every question they cover. Do not sample questions and then build the corpus
around them. The 300-questions-per-task figure in section 3 is a size estimate, not the selection rule.

### If a checkpoint fails

| Hour | Check | If it fails |
| --- | --- | --- |
| 2 | Both datasets emit passages in the contract format | Fix this before anything else |
| 6 | Both retrieval paths work on small samples, with ingest time and cost measured | Cut the corpus size |
| 26 | Both reported runs are done | Report what exists |

Hours 10 to 18 are covered by the hour 14 decision in section 7.

## References

- [FinMultiHopQA dataset and split](https://huggingface.co/datasets/domyn/FinMultiHopQA)
- [Fin-RATE dataset](https://huggingface.co/datasets/GGLabYale/Fin-RATE) and [paper](https://arxiv.org/abs/2602.07294)
- [HydraDB](https://github.com/hydra-db/hydradb) and [SelfGraph](https://github.com/hydra-db/selfgraph)
