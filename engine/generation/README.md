# Answer generation

Turns a question and a retrieval result into an answer record, the same way for every arm, and writes
`results/<dataset>/<arm>/answers.jsonl`.

Nothing here calls a model unless you pass `--allow-api-calls` together with a spending cap. The default model is
a stand-in that asks nobody, so the whole path runs offline.

| File | What it holds |
| --- | --- |
| [context.py](context.py) | The prompt, the passage header, the context rule and the prompt checksum |
| [generate.py](generate.py) | `Generator.answer()`, the three model clients and the spending cap |
| [run.py](run.py) | The runner: answers file, run manifest, resume |
| [standin.py](standin.py) | A stand-in retrieve function for running before a real retriever exists |

## Commands

From the repository root:

```bash
make questions                              # once: question text for the frozen slice
make answers SPLIT=dev ARM=standin          # offline: stand-in retrieve, stand-in model
make score SPLIT=dev ARMS=standin           # the scorer reads what it wrote
make test-generation

# A real arm, replayed from saved replies only. No API call is possible.
uv run python -m engine.generation.run --split dev --arm hybrid \
    --retrieve engine.hybrid.arms:hybrid --model claude-opus-5-5

# A real arm with paid calls. Both flags are required; --max-usd is a hard cap.
uv run python -m engine.generation.run --split dev --arm hybrid \
    --retrieve engine.hybrid.arms:hybrid --model claude-opus-5-5 --allow-api-calls --max-usd 5
```

The hybrid function requires a populated graph and the vector index. Any importable
`retrieve(question, dataset, top_k, token_budget)` that returns the contract's retrieval result works. Extra
options go in `RUN_ARGS` with `make answers`.

| Option | Meaning |
| --- | --- |
| `--split dev\|retrieval\|test` | The population to answer. No default |
| `--arm NAME` | Directory under `results/<dataset>/`. Must start with `standin` when a stand-in is used |
| `--retrieve MODULE:FUNCTION` | The retrieve function. Default: the stand-in |
| `--model ID` | The answer model. Default `stand-in`. Not fixed anywhere in the code |
| `--allow-api-calls`, `--max-usd N` | Permit paid calls, up to N dollars in this run |
| `--context-budget N` | Estimated tokens of passages shown to the model. Default 6000 |
| `--top-k N` | Passages asked of the retrieve function. Default 10 |
| `--limit N` | Answer at most N more questions, then stop |
| `--concurrency N` | Model calls in flight. Default 4 |
| `--fresh` | Ignore saved replies and saved retrievals |
| `--retry-failed` | Ask again the questions in `failures.jsonl` |

Exit status: 0 done, 1 some questions failed or had no saved reply, 2 refused before writing anything, 3 stopped at
the spending cap.

## What the model is asked

The system prompt is `SYSTEM_PROMPT` in [context.py](context.py). The user message is the passages, then the
question:

```text
<passages>
[P1] [Company: DIS | Fiscal year: FY2023 | Form 10-K]
Original passage text, unchanged.

[P2] [Company: GM | Fiscal year: FY2023 | Form 10-K]
...
</passages>

Question: ...
```

The model returns three fields: `answer`, `explanation` and `citations`, the last as passage labels such as `P1`.

- **Same for every arm.** The arm name never reaches the prompt. Two arms that retrieve the same passages in the
  same order send the same request, and the second is answered from the saved reply.
- **Text from the corpus.** A retrieval result contributes its ranked passage ids and nothing else. The header and
  the text are looked up in `data/<dataset>/corpus.jsonl`, so no arm can change what the model reads about a passage.
  The header is the one line the contract defines.
- **Graph paths are not shown to the model.** They are copied into the answer record for the frontend. Showing them
  would give graph arms a kind of information the vector arms cannot have, and the comparison is about which
  passages each arm finds.
- **Citations are checked.** A cited label becomes a passage id only if that passage was shown to the model. Anything
  else is dropped and counted in the manifest. `passage_ids` in the record is always the full ranked list from
  retrieval, including passages that did not fit the context.
- **No tools.** No arm gets a calculator or search.

### Context rule

1. Take the passages in ranked order. A repeated id is shown once.
2. Render each as its label, the header line and the unedited text. Its cost is the token estimate of that block.
3. Include a passage whole while the running total stays within the budget.
4. Cut the first passage that does not fit, at the end, to the tokens that remain, and mark it
   `[passage cut here to fit the context budget]`. If fewer than 100 tokens remain, leave it out instead.
5. Include nothing after that passage, even if it would fit.

The budget covers the passages. The system prompt (about 280 tokens) and the question are outside it.

Tokens are **estimated as one per four characters**, rounded up. A real count needs the model's tokenizer, which
needs the network. The true input and output tokens of every question are recorded once the model has answered.
The counter is a parameter of `build_context`, so a shared one can replace it.

`prompt_checksum()` covers the prompt, the templates, the header, the reply schema and the constants of the rule.
The manifest records it, and a run cannot be continued under a different one.

## Model access and caching

Model calls go through `engine/extraction/llm.py`, unchanged. It caches every reply on disk under
`.cache/generation/<dataset>/`, keyed by the model, the effort and the full request.

| Client | When | What it can do |
| --- | --- | --- |
| stand-in | `--model stand-in` (default) | Returns a fixed text that says it is a stand-in and cites the first two passages shown |
| replay | a real model, no `--allow-api-calls` | Reads saved replies. A question with no saved reply is skipped and reported |
| API | a real model with `--allow-api-calls --max-usd N` | Calls the model. The only client that can spend money or read credentials |

A rerun reads the saved replies and writes the same `answers.jsonl`, byte for byte, with no network: tokens, cost and
time in each record are the ones measured when the reply was first made. Retrieval results are saved too, under
`.cache/retrieval/<dataset>/<arm>/`, so the rerun does not need the retriever either.

**Spending cap.** Before each paid call the runner reserves its worst case: one input token per byte of prompt plus
2,000, and the full `max_tokens` of output, at the list prices in `llm.py`. If spent plus reserved plus that would
pass `--max-usd`, the call is not made and the run stops. After the call the reservation is replaced by the real
cost. A call that fails after being sent counts as its worst case. A model with no list price in `llm.py` is refused,
because its cost could not be capped.

**What `llm.py` does not offer, and how this works around it without editing it:**

- `generate()` returns the parsed reply only. Tokens and time are read from its cache file, located with its
  `_key()` method. A public way to get usage with the reply would remove that dependence on its internals.
- Its constructor always builds the Anthropic SDK client, which looks up credentials. The stand-in and replay
  clients subclass it and skip the constructor. An optional `client=` argument would make that unnecessary.
- It does not cache a declined or cut-off reply, so such a question would be asked again on every run. The runner
  lists it in `failures.jsonl` and leaves it alone until `--retry-failed`.

## Files written

`results/<dataset>/<arm>/answers.jsonl` holds one answer record per line (contracts/README.md section 4), in the
order of the split. `latency_ms` is retrieval time plus model time. `cost_usd` is the model call at list price.

`manifest.json` beside it is the run manifest ([engine/manifest.py](../manifest.py)):

| Block | Holds |
| --- | --- |
| `engine_commits`, `engine_dirty` | The commit of the code for each run that added to the file, and whether `engine/` had uncommitted changes |
| `prompts.answer` | The system prompt, the templates, the reply schema and the context rule in full, with `sha256` |
| `models` | The answer model id |
| `inputs` | The id file, the questions file and the corpus, each with its checksum |
| `frozen` | The frozen id files with their checksums. The gold passages are not listed and never opened |
| `environment` | The Python version, the pinned package versions and the checksum of `uv.lock` |
| settings | `split`, `arm`, `retrieve`, `retrieve_settings`, `effort`, `max_tokens`, `context_budget`, `top_k`, `context_rule` |
| `counts`, `usage`, `this_run` | Questions answered, failed and remaining; tokens and cost; what this run asked, read from disk and paid |

`make eval` reruns a saved run from this manifest alone, so it has to be complete enough to do that.

**Resume.** Run the same command again. Answered questions are not asked again, and a line cut short by an
interruption is dropped and redone. The runner refuses to continue a directory whose manifest differs in split, arm,
model, effort, budget, `top_k`, retrieve function, prompt or inputs: answers made two ways cannot share a file.

**Stand-ins cannot pass for results.** A run that uses the stand-in model or the stand-in retrieve function must
write to an arm whose name starts with `standin`. The manifest says `"stand_in": true` and the answers begin
`[stand-in]`.

The runner reads question ids, question text and the corpus. It never opens the gold passages or the reference
answers; a test watches every file opened during a run.

## Cost estimate

**An estimate, not a measurement.** No model has been called. Assumptions: the default 6,000-token context budget,
about 7,500 real input tokens per question (the prompt measures 6,300 at four characters per token and financial
tables tokenize less efficiently), 800 output tokens including the model's thinking, list prices from `llm.py`, no
batch discount, and no saving from arms that retrieve the same context.

| Model | Per question | 360 questions, one arm | 1,948 questions, one arm |
| --- | --- | --- | --- |
| `claude-opus-5-5` ($4 / $20 per million) | $0.046 | $17 | $90 |
| `claude-sonnet-5-5` ($2 / $10) | $0.023 | $8 | $45 |
| `claude-haiku-5-5` ($0.10 / $0.50) | $0.0012 | $0.40 | $2.20 |

Five arms cost up to five times as much. Run the 90 tuning questions first: the runner prints the measured cost per
question, which replaces this table.

## Choices to confirm

These are proposals until both owners agree.

1. The prompt in `SYSTEM_PROMPT`, including "say which part is missing instead of guessing".
2. The context rule above: cut the first passage that does not fit, then stop.
3. The token estimate of one per four characters.
4. **The context budget.** At 6,000 estimated tokens about seven average passages fit; ten need about 8,500. On the
   tuning questions the stand-in retriever, which favours long passages, had five of its ten shown on average, and
   a passage was cut in most questions. Whatever the value, the retrieval scores still use all ten.
5. Graph paths are not shown to the answer model.
6. Citations by label, with labels that name no shown passage dropped.
7. The answer model, effort (`low`, as in `llm.py`) and `max_tokens` (8000).
8. `latency_ms` as retrieval plus model time, and `cost_usd` as the model call only. The retrieval result in the
   contract has no cost field, so an arm's own retrieval cost cannot be carried into the record.
