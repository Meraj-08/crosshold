# Answer generation

Turns a question and a retrieval result into an answer record, the same way for every arm, and writes
`results/<dataset>/<arm>/answers.jsonl`.

Nothing here calls a model unless you pass `--allow-api-calls` together with a spending cap. The default model is
a stand-in that asks nobody, so the whole path runs offline.

| File | What it holds |
| --- | --- |
| [context.py](context.py) | The prompt, the passage header, the context rule and the prompt checksum |
| [generate.py](generate.py) | `Generator.answer()`, the four model clients and the spending cap |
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

# The same through `claude -p` on the signed-in subscription: no API key, no charge. See below.
uv run python -m engine.generation.run --split dev --arm hybrid --retrieve engine.hybrid.arms:hybrid \
    --model claude-sonnet-5-5 --transport claude-code --allow-model-calls --max-usd 20 --concurrency 8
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
| `--allow-api-calls`, `--max-usd N` | Permit model calls, up to N dollars in this run. `--allow-model-calls` is the same flag |
| `--transport api\|claude-code` | How the model is reached. Default: `CROSSHOLD_ANSWER_TRANSPORT`, else `api` |
| `--context-budget N` | Estimated tokens of passages shown to the model. Default 6000 |
| `--top-k N` | Passages asked of the retrieve function. Default 10 |
| `--limit N` | Answer at most N more questions, then stop |
| `--concurrency N` | Model calls in flight. Default 4 |
| `--fresh` | Ignore saved replies and saved retrievals |
| `--retry-failed` | Ask again the questions in `failures.jsonl` |

Exit status: 0 done, 1 some questions failed or had no saved reply, 2 refused before writing anything, 3 stopped at
the spending cap or at the subscription's usage limit.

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

Tokens are **estimated as one per four characters**, rounded up, with **each run of whitespace counted as one
character**. The text is sent unedited, table padding included; a tokenizer encodes a run of spaces in far fewer
tokens than characters / 4, and counting raw padding made a wide table cost up to 16 times its content (one passage,
126,000 characters, 1,909 estimated tokens once its padding is collapsed). The same estimator is the retrieval
budget's (`engine/hybrid/budget.py`), for every arm. A real count needs the model's tokenizer, which
needs the network. The true input and output tokens of every question are recorded once the model has answered.
The counter is a parameter of `build_context`, so a shared one can replace it.

`prompt_checksum()` covers the prompt, the templates, the header, the reply schema and the constants of the rule.
The manifest records it, and a run cannot be continued under a different one.

## Model access and caching

Model calls go through `engine/extraction/llm.py`. It caches every reply on disk under `.cache/generation/<dataset>/`,
keyed by the model, the effort and the full request; for the claude-code transport the key also holds the transport,
so a reply made through `claude -p` is never replayed as an API reply or the other way round (API keys are unchanged).

| Client | When | What it can do |
| --- | --- | --- |
| stand-in | `--model stand-in` (default) | Returns a fixed text that says it is a stand-in and cites the first two passages shown |
| replay | a real model, no `--allow-api-calls` | Reads saved replies. A question with no saved reply is skipped and reported |
| API | a real model with `--allow-api-calls --max-usd N` | Calls the model. The only client that can spend money or read credentials |
| claude-code | the same with `--transport claude-code` | Calls the model through `claude -p` on the subscription. Never builds the SDK client, never falls back to the API |

Without `--allow-api-calls`, `--transport claude-code` replays saved claude-code replies only.

A rerun reads the saved replies and writes the same `answers.jsonl`, byte for byte, with no network: tokens, cost and
time in each record are the ones measured when the reply was first made. Retrieval results are saved too, under
`.cache/retrieval/<dataset>/<arm>/`, so the rerun does not need the retriever either.

**Spending cap.** Before each paid call the runner reserves its worst case: one input token per byte of prompt plus
2,000, and the full `max_tokens` of output, at the list prices in `llm.py`. If spent plus reserved plus that would
pass `--max-usd`, the call is not made and the run stops. After the call the reservation is replaced by the real
cost. A call that fails after being sent counts as its worst case. A model with no list price in `llm.py` is refused,
because its cost could not be capped.

### Answering through `claude -p`

`--transport claude-code` (or `CROSSHOLD_ANSWER_TRANSPORT=claude-code`; unknown values are refused) sends each request
through headless Claude Code, [engine/extraction/claude_code.py](../extraction/claude_code.py), on the signed-in
Claude subscription. It is separate from extraction's `CROSSHOLD_LLM_TRANSPORT`, which generation still refuses.

- **Same request.** Model, effort, system prompt, user text (passages within the 6,000-token budget, then the
  question) and the output schema are byte for byte those the API path sends; a test compares the two.
- **No API, ever.** `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from the child's environment, and no
  SDK client is built: a failure is a failure, not a fallback.
- **Permission and cap.** It still needs `--allow-api-calls` (alias `--allow-model-calls`) and `--max-usd`. The cap
  then counts list-price equivalents of the tokens, not charges. `claude -p` ignores `max_tokens`, so the
  reservation per call is an estimate, not a bound.
- **Retries.** Rate limits, 429, overloaded, 529, 5xx, timeouts and usage-limit errors are asked again inside the
  transport: `CROSSHOLD_CLAUDE_RETRIES` more times (default 4), waiting `CROSSHOLD_CLAUDE_BACKOFF_S` seconds (default
  5) doubling up to `CROSSHOLD_CLAUDE_MAX_BACKOFF_S` (default 120), with jitter. Other errors (a reply that does not
  match the schema, a refusal) are not. `CROSSHOLD_CLAUDE_TIMEOUT` (default 600 s) bounds one call.
- **Failures.** A question that still fails goes to `failures.jsonl`; marked `"transient": true` it is asked again by
  the next run, otherwise only with `--retry-failed`. A failed call gives its reservation back instead of counting
  its worst case: it cost no money, and a burst of throttled calls must not use up the cap. A usage-limit error stops
  the run; run the same command later.
- **Not comparable with the API.** `claude -p` adds its own scaffolding to every call, so `input_tokens` and `cost_usd`
  differ from what the API would report. Measured once (claude-sonnet-5-5, one dev question, 4 passages shown):
  8,475 input tokens reported against 6,325 estimated for the system prompt and user text, about 2,150 more; 379
  output tokens; 5.2 s for the call. The manifest says so in `transport_note`.

**What `llm.py` does not offer, and how this works around it without editing it:**

- `generate()` returns the parsed reply only. Tokens and time are read from its cache file, located with its
  `_key()` method. A public way to get usage with the reply would remove that dependence on its internals.
- Its constructor always builds the Anthropic SDK client, which looks up credentials. The stand-in and replay
  clients subclass it and skip the constructor. An optional `client=` argument would make that unnecessary.
- It does not cache a declined or cut-off reply, so such a question would be asked again on every run. The runner
  lists it in `failures.jsonl` and leaves it alone until `--retry-failed` (transient failures: until the next run).

## Files written

`results/<dataset>/<arm>/answers.jsonl` holds one answer record per line (contracts/README.md section 4), in the
order of the split. `latency_ms` is retrieval time plus model time. `cost_usd` is the model call at list price.
`model` and `transport` (`api`, `claude-code` or `stand-in`) say how the answer was made.

`manifest.json` beside it is the run manifest ([engine/manifest.py](../manifest.py)):

| Block | Holds |
| --- | --- |
| `engine_commits`, `engine_dirty` | The commit of the code for each run that added to the file, and whether `engine/` had uncommitted changes |
| `prompts.answer` | The system prompt, the templates, the reply schema and the context rule in full, with `sha256` |
| `models`, `transport` | The answer model id, and how it was reached: `api`, `claude-code` or `stand-in` |
| `transport_note` | claude-code only: its token counts are not comparable with the API's, and its costs are list-price equivalents, not charges |
| `inputs` | The id file, the questions file and the corpus, each with its checksum |
| `frozen` | The frozen id files with their checksums. The gold passages are not listed and never opened |
| `environment` | The Python version, the pinned package versions and the checksum of `uv.lock` |
| settings | `split`, `arm`, `retrieve`, `retrieve_settings`, `effort`, `max_tokens`, `context_budget`, `top_k`, `context_rule` |
| `counts`, `usage`, `this_run` | Questions answered, failed and remaining; tokens and cost; what this run asked, read from disk and paid |

`make eval` reruns a saved run from this manifest alone, so it has to be complete enough to do that.

**Resume.** Run the same command again. Answered questions are not asked again, and a line cut short by an
interruption is dropped and redone. The runner refuses to continue a directory whose manifest differs in split, arm,
model, transport, effort, budget, `top_k`, retrieve function, prompt or inputs, or that holds an answer made with
another model or transport: answers made two ways cannot share a file.

**One model and one route per split.** A real run is refused when another arm's saved run of the same dataset and
split (`results/<dataset>/*/manifest.json`, stand-ins excepted) used another answer model or transport. The error
names that arm.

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
3. The token estimate of one per four characters, whitespace runs counted once.
4. **The context budget.** At 6,000 estimated tokens about seven average passages fit; ten need about 8,500. On the
   tuning questions the stand-in retriever, which favours long passages, had five of its ten shown on average, and
   a passage was cut in most questions. Whatever the value, the retrieval scores still use all ten.
5. Graph paths are not shown to the answer model.
6. Citations by label, with labels that name no shown passage dropped.
7. The answer model, effort (`low`, as in `llm.py`) and `max_tokens` (8000).
8. `latency_ms` as retrieval plus model time, and `cost_usd` as the model call only. The retrieval result in the
   contract has no cost field, so an arm's own retrieval cost cannot be carried into the record.
