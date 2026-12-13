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
New requests require OPENAI_API_KEY and both `--live` and `--cap-usd N` in
JUDGE_ARGS. The cap covers one invocation. Before each call the judge reserves
the full standard input limit plus 256 output tokens ($0.301152 for mini),
then charges actual usage at the configured rates. This can stop a run early.
There are no automatic retries. Completed replies survive interruption.
Replay with the same settings to reuse them. Provider adapters supply a name,
maximum request cost and a reply method returning text, token counts and cost.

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

### Error types

Each question has one outcome, so the five shares add up to 100%.

| Outcome | Condition |
| --- | --- |
| complete (`chain`) | Every gold passage retrieved |
| `outcome_incomplete_chain` | Some gold passages retrieved, not all |
| `outcome_wrong_company` | No gold passage, and nothing from any company the gold passages belong to |
| `outcome_wrong_fiscal_year` | No gold passage; a gold company was reached, but none of its gold filings |
| `outcome_missing_evidence` | No gold passage although a gold filing was reached, or nothing was returned at all |

The same three causes are also counted per missed gold passage, as a share of the question's gold passages:
`miss_wrong_company`, `miss_wrong_fiscal_year` and `miss_missing_evidence`. Together with `recall` they add up to 1,
so they show why an incomplete chain is incomplete.

Company and year are read from the passage id (`DIS_10k_2023.pdf|...`). The year is the benchmark's file-name
label, which is not the fiscal period for every filing (the 2022 files of the calendar-year companies cover 2021).
Gold and retrieved passages use the same label, so the count is consistent, but "wrong fiscal year" means "another
filing of the same company".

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

Everything is reported for all questions and by `question_type`, `hop_count`, `topology` and `sector`. The first
three come from the question id. Sector comes from the companies of the gold passages; a question whose gold
passages span two sectors is `Mixed`.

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
- `verdict` is `tie` when p is at least 0.05, otherwise `a_higher` or `b_higher`. Higher is worse for the error
  measures and for cost. The p-values are not adjusted for the number of comparisons.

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
