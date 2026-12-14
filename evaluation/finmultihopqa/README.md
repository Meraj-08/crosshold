# FinMultiHopQA scoring

`score.py` scores saved runs against the frozen gold passages. It reads
`results/finmultihopqa/<arm>/answers.jsonl` in the format of [contracts/README.md](../../contracts/README.md)
section 4 and the files in `datasets/finmultihopqa/frozen/`. It uses the Python standard library only, makes no
model call and gives the same output on every run.

## Blind answer grading

Run from the repository root after saving the arms' answers and downloading
`data/finmultihopqa/test.parquet`. Only the separate judge process reads reference
answers. The default offline stand-in checks exact matches after trimming candidate
whitespace. Use it to test the pipeline. Its output is marked `offline`.

```sh
make judge SPLIT=dev ARMS="vector hybrid"
# Copy the --labels-dir argument printed by the judge into SCORE_ARGS.
make score SPLIT=dev ARMS="vector hybrid" SCORE_ARGS="--labels-dir PATH_FROM_JUDGE"
```

The judge reads just id, question and answer for the selected split. Each model
request contains the rubric and a JSON object with question, reference and
candidate. Identical triples share one decision. Unique items are sorted by hash
then shuffled with `--seed` (default 20261213). The prompt lives in
[`judge.py`](judge.py) as PROMPT. Its UTF-8 SHA-256 is recorded in every label file.

Proposed rubric for both owners to confirm:

- Correct earns 10 for all material parts with equivalent wording or units.
  After conversion allow half a unit at the requested precision, otherwise the
  reference precision. Check fiscal period, company, sign, scale, currency,
  denominator and percentage points.
- Partial earns 1–9 proportionally for at least one correct substantive part.
- Incorrect earns 0 for a wrong central result, no correct part or an unsupported
  claim of missing information. Accept unavailability only where the reference
  agrees. Absent and blank answers always receive zero without a call.

Labels and short reasons live under the ignored evaluator directory
`.judge/<model>/<prompt hash>/<arm>/<split>.json`. Keep this directory private.
Its cache holds each raw reply, latency, token counts and USD cost keyed by a hash
of the triple. Scoring verifies answer hashes, question coverage and common judge
settings. It reports strict Correct and Partial separately with Wilson intervals,
and the 0–10 mean with a bounded t interval. The same breakdowns and paired
tests apply. Omit `--labels-dir` for the original retrieval and citation report.

For Claude answers the proposed judge is `gpt-5.4-mini-2026-03-17`.
At an assumed 1,000 uncached input and 100 output tokens per unique item,
[standard prices](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
of $0.75 and $4.50 per million imply $0.432 for 360 or $2.3376 for 1,948
per arm before deduplication. These are estimates. A single judge can differ
from the benchmark ensemble.

Select a snapshot with `JUDGE_ARGS="--model gpt-5.4-mini-2026-03-17"` for
cache-only replay. The other supported snapshot is
[`gpt-5.4-2026-03-05`](https://developers.openai.com/api/docs/models/gpt-5.4).
New API requests require OPENAI_API_KEY and both `--live` and `--cap-usd N` in
JUDGE_ARGS. The cap covers one invocation. Before each call the judge reserves
the full standard input limit plus 256 output tokens ($0.301152 for mini),
then charges actual usage at the configured rates. This can stop a run early.
The API adapter does not retry. Completed replies survive interruption.
Replay with the same settings to reuse them. Provider adapters supply a name,
maximum request cost and a reply method returning text, token counts and cost.

### Optional ChatGPT subscription judge

With Codex CLI 0.164.0 on PATH, confirm `codex login status` says ChatGPT. The tested
account rejected both `gpt-5.4-mini-2026-03-17` and `gpt-5.4-mini`. It accepted
`gpt-5.6-luna`, an **alternate, unofficial judge**. The CLI JSON events did not
report a separate backend snapshot. Labels record the explicit `-m` selection.
There is no automatic fallback to another model or the OpenAI API.

From the repository containing the five saved dev answer files and the benchmark parquet:

```sh
CROSSHOLD_JUDGE_TRANSPORT=codex make judge SPLIT=dev \
  ARMS="vector vector_filtered selfgraph_stock hybrid hybrid_no_walk" \
  JUDGE_ARGS="--model gpt-5.6-luna --live --cap-usd 0.01 --workers 2"
```

Each uncached verdict uses the signed-in ChatGPT subscription and records USD 0 in
API charges. The positive cap remains required for live calls. It does not limit
subscription quota. The child environment excludes API keys. Each ephemeral,
read-only process receives the rubric and blind triple via a temporary instructions
file, with stdin closed, a strict output schema, approval prompts disabled and tool
events rejected. Temporary files are removed when the process finishes.

Use 1–4 workers (default 2). A transient rate limit pauses new calls with shared
backoff of 15, 30 and 60 seconds plus jitter. A quota error stops the run. Rerun
the same command to resume. For cache-only replay omit `--live --cap-usd 0.01`.
The same seed, prompt hash and triple keys apply. The subscription cache, labels
and `manifest-dev.json` live under `.judge/codex/<model>/<prompt hash>/` to keep
API and CLI provenance distinct. Pass the printed `--labels-dir` to the scorer.
Set the same transport for `make eval` replay with the same judge model.

## Commands

From the repository root:

```bash
# Score one population. --split has no default.
make score SPLIT=dev ARMS="vector vector_filtered hybrid"
uv run python evaluation/finmultihopqa/score.py --split retrieval vector hybrid --retrieval-only
uv run python evaluation/finmultihopqa/score.py --split test vector hybrid \
    --build hybrid:cost_usd=42.50,seconds=1800 --pair hybrid vector \
    --out results/finmultihopqa/scores_test.json --per-question results/finmultihopqa/rows_test.jsonl

# Tests, on synthetic answers in fixtures/
make test
uv run python -m unittest discover -s evaluation/finmultihopqa
```

The `make` targets run through `uv run`. The scorer has no dependencies, so any Python 3.12 or later also runs it
directly. Extra options go in
`SCORE_ARGS`, for example `make score SPLIT=dev ARMS="vector hybrid" SCORE_ARGS="--k 5"`.

| Option | Meaning |
| --- | --- |
| `--split dev\|retrieval\|test` | The one population to score: the 90 tuning questions, the 1,948 reported questions, or the balanced 360 |
| `--k N` | Rank cutoff for every retrieval measure. Default 10 |
| `--retrieval-only` | The run generated no answers: citations are not scored, and cost and latency describe retrieval alone |
| `--require-complete` | Refuse if an arm has no record for a question of the split |
| `--pair A B` | Compare A minus B. Repeatable. Default: every pair of the arms given |
| `--build ARM:cost_usd=N,seconds=N,input_tokens=N,output_tokens=N` | Totals of an arm's graph build. Repeatable |
| `--spread-over N` | Questions to spread the build over. Default: the size of the split |
| `--out FILE`, `--per-question FILE` | Write the full result as JSON, and one line per arm and question |
| `--results-dir`, `--frozen-dir` | Read answers or the frozen files from somewhere else |

From Python: `result, rows = score.score("dev", ["vector", "hybrid"])`. Only an evaluation runner may import this
module, because it loads the gold passages. Nothing it prints or writes contains a gold passage id.

## What is scored

Every measure is a number per question. A figure is the mean of that number over the questions of the split, or
of a group.

### Retrieval, from `passage_ids`

The first `k` ids are used, in the order returned. A repeated id uses up a rank.

| Name | Per question |
| --- | --- |
| `recall` | Share of the question's distinct gold passages among the first `k` |
| `mrr` | 1 / rank of the first gold passage among the first `k`, or 0 |
| `chain` | 1 if every distinct gold passage is among the first `k` |

These three are **strict**: scored against the frozen gold passage ids. They are the headline figures, and a test
holds them to the last digit against the scorer's output from before anything below was added
(`fixtures/expected/`).

### Twin-aware figures, beside the strict ones

`DIS_10k_2023.pdf` and `DIS_10k_2024.pdf` are two text extractions of one filing, Disney's fiscal 2024 10-K. Where
both files hold the same page and chunk with the same content, the corpus has that content twice, and a system that
retrieves one copy is scored a miss when the gold names the other.

| Name | Per question |
| --- | --- |
| `recall_twin` | Like `recall`, but a passage counts for its twin, and gold that holds both twins counts them as one |
| `chain_twin` | Like `chain`, on the same footing |

- The twins are the 25 pairs in [twins.json](twins.json), built by `label_audit.py` from corpus text alone: the same
  page and chunk in those two files, at least 25 letters and digits each, and equal or nearly equal text when only
  letters and digits are compared. Twenty pairs are equal, five nearly so.
- Nothing else is a twin. A near-empty passage is not, and neither is a paragraph a company repeats in every year's
  filing: those are separate disclosures. The scorer refuses a map that pairs anything but those two files.
- They can only raise a figure. On the reported questions the most they can add is 2.5 points of recall and 4.4 of
  whole chain, all of it in the 133 questions with gold in those two files.
- MRR, the outcomes, the missed-passage causes and the citation figures stay strict and have no twin-aware version.
- If two arms rank differently under the strict and the twin-aware figures, report both and say so.

### Error types

Each question has one outcome, so the five shares add up to 100%.

| Outcome | Condition |
| --- | --- |
| complete (`chain`) | Every gold passage retrieved |
| `outcome_incomplete_chain` | Some gold passages retrieved, not all |
| `outcome_wrong_company` | No gold passage, and nothing from any company the gold passages belong to |
| `outcome_wrong_fiscal_year` (right company, another filing) | No gold passage; a gold company was reached, but none of its gold filings |
| `outcome_missing_evidence` | No gold passage although a gold filing was reached, or nothing was returned at all |

The same three causes are also counted per missed gold passage, as a share of the question's gold passages:
`miss_wrong_company`, `miss_wrong_fiscal_year` and `miss_missing_evidence`. Together with `recall` they add up to 1,
so they show why an incomplete chain is incomplete.

**Read `wrong_fiscal_year` as "right company, another filing".** The report text says so; the two keys keep their
names so saved results stay comparable. Company and year are read from the passage id (`DIS_10k_2023.pdf|...`), and
the year is the benchmark's file-name label, not always the fiscal year:

- For COP, CVX, DUK, GM, NEE, SO and XOM the file named 2022 is the fiscal 2021 10-K. Their 2023 and 2024 files
  match their year.
- `DIS_10k_2023.pdf` and `DIS_10k_2024.pdf` are the same filing. Retrieving the 2024 copy of a passage whose gold is
  the 2023 copy is counted here as another filing, although it is the same one. The twin-aware figures show how
  much that matters.

Gold and retrieved passages use the same label, so the counts are consistent. The label itself is not corrected:
the questions were written against it.

### Failures by cause and question type

Each arm also gets `failures`: counts, not shares, for all questions and for each question type.

| Block | A question fails when | Causes |
| --- | --- | --- |
| `retrieval` | Its whole chain is not in the first `k` | `wrong_company`, `wrong_year`, `missing_evidence`, `incomplete_chain`: the question's outcome above |
| `answers` | Its answer is not judged Correct. Present only with `--labels-dir` | The retrieval cause, or `evidence_complete` when the whole chain was retrieved and the answer is still not correct |
| `judge_dependent` | | `incompatible_definition` and `calculation_error`: listed, `null`, not counted |

`wrong_year` is the outcome `wrong_fiscal_year`: right company, another filing.

An incompatible definition or a calculation error is a reason an answer fails with its evidence in hand, so both
sit inside `evidence_complete`. Telling them apart needs a judge that names the cause. The judge returns a
verdict, a score and a one-sentence reason, and no cause, so the scorer marks the two as judge-dependent and does
not guess them from the reason text.

### Citations, from `citations`

Scored apart from `passage_ids`, as a set with no cutoff.

| Name | Per question |
| --- | --- |
| `citation_recall` | Share of the gold passages that are cited |
| `citation_precision` | Share of the cited passages that are gold; 0 when nothing is cited |
| `citation_chain` | 1 if every gold passage is cited |
| `citation_unretrieved` | 1 if a cited passage is not in the record's own `passage_ids` |

### Cost and latency

`cost_usd`, `input_tokens` and `output_tokens`: mean per question with its interval, and the total. `latency_ms`:
mean, median and p95, each with an interval. Quantiles interpolate linearly between order statistics. These cover
the questions an arm answered, and `n` says how many.

A graph build given with `--build` is reported on its own under `build` and never added to the plain means. Each
cost figure it touches gains `mean_with_build`: the mean plus the build total divided by `--spread-over`.

### Breakdowns

Everything is reported for all questions and by `question_type`, `hop_count`, `topology`, `sector` and
`label_status`, each with the same intervals and paired comparisons. The first
three come from the question id. Sector comes from the companies of the gold passages; a question whose gold
passages span two sectors is `Mixed`.

`label_status` groups questions by the files their gold passages are in:

| Value | Gold passages | Reported questions |
| --- | --- | --- |
| `correct` | Only in files whose name carries the right year | 941 |
| `seven_2022` | At least one in a 2022-named file of the seven calendar-year companies (content is fiscal 2021) | 874 |
| `disney_2023_2024` | At least one in `DIS_10k_2023.pdf` or `DIS_10k_2024.pdf` (one filing, held twice) | 133 |

No question is in both of the last two groups. More than half the reported questions are outside `correct`, so they
cannot be set aside; the breakdown shows whether a result depends on them.

## Evaluating saved runs: `make eval` and `make eval-fresh`

[evaluate.py](evaluate.py) recomputes the scores of saved runs. A saved run is `results/finmultihopqa/<arm>/` with
`answers.jsonl` and the manifest the generation runner wrote.

```bash
make eval SPLIT=test                                   # replay: no API call is possible
make eval SPLIT=test ARMS="vector hybrid" JUDGE_MODEL=gpt-5.4-mini-2026-03-17
make eval-fresh SPLIT=test REAL_API=1 MAX_USD=25       # regenerate: spends money, up to the cap
```

**Replay from committed rows.** Without saved runs (a fresh clone), or with `ROWS=1`, `make eval` instead runs
[replay_rows.py](replay_rows.py): it rebuilds the scorer's inputs from `results/finmultihopqa/rows_v2/` (ids and numbers,
no text), re-scores the official v2 score files with the options recorded there, and checks them against the committed
ones exactly, and prints `ALL METRICS MATCH THE PUBLISHED SCORES`. `engine`, `arms.*.answers` and
`arms.*.answers_sha256` describe the original run and cannot be recomputed from rows: the replayed files keep the
original values (copied from the rows' manifest) and add a `replay` block with the replay's own values, which is the
only part skipped by the comparison. Standard library only, no `data/`.

**Replay (`make eval`).** For each arm it reruns the saved run from the saved retrievals and model replies into a
scratch directory, using the retrieve function, model, effort, budget and `top_k` its manifest records. It then
checks that the answers come out byte for byte the same as the saved ones, replays the judge from its saved
verdicts when `JUDGE_MODEL` is given, and runs the scorer. Nothing saved is modified. It exits 1 if an arm does
not reproduce, which happens when the answers file was changed after the run or a saved reply or retrieval is gone;
a missing one is reported and never fetched again.

**Fresh (`make eval-fresh`).** Every response is made again, with an empty cache of its own, into
`results/finmultihopqa/eval-fresh/<split>/<time>/`. Saved runs and their caches are left alone, so `make eval` still
reproduces them afterwards. If any arm or the judge uses a real model the command is refused without both
`REAL_API=1` and `MAX_USD`, and it says what the saved answers cost when first made. The cap covers the whole
command: each arm gets what the arms before it left, and the run stops when the next call could pass it.

Both write `manifest.json`, `scores.json`, `report.txt` and `rows.jsonl` under `results/finmultihopqa/eval/<split>/`
(or the fresh directory). Those directories are not committed.

| Manifest block | Holds |
| --- | --- |
| `engine`, `environment` | The commit and whether it was clean; Python, package versions, `uv.lock` checksum |
| `frozen`, `inputs` | The frozen id files and the gold passages by checksum; the corpus, the questions, the twin map, any ingest manifest |
| `prompts`, `models` | The answer prompt in full with its checksum; the judge prompt's checksum; the model of each arm and of the judge |
| `settings` | Arms, `k`, the bootstrap's resamples and seed, each arm's context budget and `top_k` |
| `arms.<arm>` | The saved manifest and answers by checksum, whether the replay matched them, and whether the prompt is unchanged |
| `measured` | What the responses cost and how long they took **when they were first made** |
| `replay` or `this_run` | How long this command took, how many model calls it made and what it paid |

`measured` and `replay` are never added together. Replay time is the time to read saved responses back; it is not a
measurement of the system.

## Label audit

`label_audit.py` reproduces the counts behind the two sections above and keeps two files in step with the data:

```bash
make audit                                                   # print the counts; check the two files
uv run python evaluation/finmultihopqa/label_audit.py --write   # rebuild them
```

- [twins.json](twins.json): the 25 twin pairs.
- [question_tags.json](question_tags.json): questions whose named year disagrees with the fiscal period of their
  evidence. `asks_2022_evidence_fiscal_2021` marks 548 questions (526 reported, 81 of the 360) that name 2022 and not
  2021 while a gold passage is in a seven-company 2022 file. `asks_2023_evidence_disney_fiscal_2024` marks 21 (all
  reported, 1 of the 360) that name 2023 and not 2024 while a gold passage is in `DIS_10k_2023.pdf`. The file is for
  showing answer accuracy with and without these questions once answers are judged. The scorer does not read it yet.

Both files and the script are evaluator code. The tags are derived from the gold passages, so nothing that
retrieves or answers may read them. The script needs the corpus and the question text on disk (`make freeze`,
`make questions`) and prints counts only.

## Populations

- One split per run, named in the output with its size and the checksum of its id file.
- A reported score refuses a file that holds a tuning question, and a tuning score refuses a file that holds a
  reported question. Scoring `test` ignores records for the other reported questions and says how many.
- A question id outside the frozen slice, a second record for a question, a record for another arm or dataset, a
  malformed id list or a missing or negative cost field is refused with the file and line. A refusal prints
  nothing but the reason and exits with status 2.
- A question with no record scores as an empty retrieval with no citations: zero on every measure, outcome
  missing evidence. It stays in every denominator and every paired comparison, and the report says how many are
  missing. Cost is the exception, since an unanswered question has none.

## Intervals and paired comparisons

- 0 or 1 measures: 95% Wilson interval.
- Other means: 95% t interval. An interval of zero width means every question in the group scored the same.
  A single question has no interval.
- Median and p95: 95% interval from order statistics, with no assumption about the distribution. A bound is
  `null` when the group is too small to place it (the top of p95 needs 72 questions).
- Paired comparison, arm A minus arm B on the same questions: mean difference with its 95% t interval, the count
  of questions where A is higher, tied and lower, and a two-sided paired sign-flip test. The test is exact up to
  15 non-zero differences and uses the normal approximation beyond; on 0 or 1 measures it is McNemar's test.
- **Paired bootstrap**, on every paired figure as `bootstrap_ci95`: the questions are resampled with replacement
  2,000 times, both arms' values moving together, and the interval is the 2.5th to 97.5th percentile of the mean
  difference. The seed is fixed (20261213, `--seed`), and each figure draws from it by pair, group and name, so the
  intervals are the same on every run and do not depend on which other arms are scored. `--bootstrap-reps 0` turns
  it off. It adds about 11 seconds per pair of arms on the 1,948 reported questions.
- `verdict` is `tie` when p is at least 0.05, otherwise `a_higher` or `b_higher`. It follows the sign-flip test,
  not the bootstrap. Higher is worse for the error measures and for cost. The p-values are not adjusted for the
  number of comparisons.

## Choices to confirm

These are not fixed by the design document. They are what the scorer does until both owners agree otherwise.

1. MRR is cut at `k` like recall, so arms that return lists of different length are compared alike.
2. The outcome definitions above, including that an empty retrieval counts as missing evidence.
3. A missing record scores zero instead of being dropped.
4. `citation_precision` is 0 when nothing is cited.
5. Sector comes from the gold passages' companies. It differs from the benchmark's own `sector` column on 8 of
   the 2,038 questions (6 that the benchmark files under Information Technology, 2 cross-sector questions).
6. The graph build is spread over the questions of the scored split unless `--spread-over` says otherwise.
7. Analytic intervals and tests in place of the bootstrap, so the scorer needs no packages and no seed.
8. Topology is reported as a fourth breakdown, because the claim under test is about cross-company questions.
9. The twin rule: same page and chunk in the two Disney files, at least 25 letters and digits, equal text or a
   similarity of at least 0.9 on letters and digits. It gives 25 pairs.
10. Twin-aware figures exist for recall and whole chain only, and the strict figures remain the headline.
11. `label_status` puts both Disney files in one group, the mislabelled 2023 file and the correctly named 2024 file,
    because the twin problem touches both.
12. The paired bootstrap: percentile interval, 2,000 resamples, seed 20261213. It sits beside the t interval and
    the sign-flip test and does not replace them or decide `verdict`.
13. An answer failure with the whole chain retrieved is counted as `evidence_complete`. Splitting it into
    incompatible definition and calculation error is left to a judge that names the cause.
