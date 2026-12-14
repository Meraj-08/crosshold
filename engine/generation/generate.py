"""Turn a question and a retrieval result into an answer record (contracts/README.md section 4).

Model access goes through engine/extraction/llm.py, unchanged: every reply is cached on disk by that
client, keyed by the full request, so a rerun reads the saved reply and makes no call.

Four clients, all with llm.py's interface:
  stand_in_client()     no model at all: a fixed reply, for running the whole path offline
  replay_client()       a real model's saved replies only; a request with no saved reply raises NotCached
  api_client()          the real client on the API. The only one that can spend money or look up credentials.
  claude_code_client()  the real model through headless Claude Code (`claude -p`) on the signed-in subscription
                        (engine/extraction/claude_code.py). Never builds the SDK client, never falls back to the API.

The answer transport, "api" or "claude-code", is chosen with CROSSHOLD_ANSWER_TRANSPORT (or the runner's --transport).
CROSSHOLD_LLM_TRANSPORT is extraction's and is refused here. The two transports send the same request (model, effort,
system prompt, user text, output schema) and keep separate saved replies: a claude-code reply is never replayed as an
API reply or the other way round.

The generator reads the question, the retrieved passages and nothing else. It never opens the gold
passages, the reference answers or any mapping from questions to passages.
"""
import hashlib, json, math, os, re
from types import SimpleNamespace

from engine.extraction.llm import PRICES, CachedAnthropic

from .context import DEFAULT_CONTEXT_BUDGET, SYSTEM_PROMPT, Answer, build_context, estimate_tokens, resolve_passages

STAND_IN_MODEL = "stand-in"
STAND_IN_ARM = "standin"       # results of a run that used a stand-in must go under an arm with this prefix
DEFAULT_EFFORT, DEFAULT_MAX_TOKENS = "low", 8000  # llm.py's own defaults
PROMPT_OVERHEAD_TOKENS = 2000  # allowance, in the worst-case estimate, for what the API adds to a request
TRANSPORTS = ("api", "claude-code")
STAND_IN_TRANSPORT = "stand-in"   # what an answer record of the stand-in model says it went through


def answer_transport(value=None, env=None):
    """The answer transport: `value`, else CROSSHOLD_ANSWER_TRANSPORT, else "api". Anything else is refused."""
    value = value or (os.environ if env is None else env).get("CROSSHOLD_ANSWER_TRANSPORT") or "api"
    if value not in TRANSPORTS:
        raise ValueError(f"answer transport {value!r}: use {' or '.join(TRANSPORTS)}")
    return value


class NotCached(RuntimeError):
    """Replay only: this request has no saved reply, and no API call is allowed."""


class BudgetExceeded(RuntimeError):
    """The next paid call could take spending over the cap, so it was not made."""


class Budget:
    """A hard cap in dollars on paid model calls. Each call reserves its worst case before it is made
    and settles to its real cost afterwards, so spending cannot pass the cap even with calls in flight."""

    def __init__(self, max_usd):
        if not math.isfinite(max_usd) or max_usd < 0:
            raise ValueError("cap must be finite and nonnegative")
        self.max_usd, self.spent, self.reserved, self.paid_calls = float(max_usd), 0.0, 0.0, 0

    def reserve(self, usd):
        if self.spent + self.reserved + usd > self.max_usd:
            raise BudgetExceeded(f"cap ${self.max_usd:.2f}: ${self.spent:.4f} spent, ${self.reserved:.4f} in flight, "
                                 f"next call could cost ${usd:.4f}")
        self.reserved += usd

    def settle(self, reserved_usd, actual_usd):
        self.reserved -= reserved_usd
        self.spent += actual_usd
        self.paid_calls += 1

    def release(self, reserved_usd):
        """Give back a reservation for a call that cost nothing."""
        self.reserved -= reserved_usd


# ---- clients ----

class AnswerClient(CachedAnthropic):
    """llm.py's client with the transport in the cache key, when it is not "api": a reply is replayed only by the
    transport that made it, and replies saved through the API before transports existed keep their keys.
    Extraction keeps llm.py's key, so its claude-code replies stay shared with the API on purpose."""

    def _key(self, system, user, output):
        if self.transport == "api":
            return super()._key(system, user, output)
        blob = json.dumps([self.model, self.effort, system, user, output.model_json_schema(), self.transport], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()


class _Offline(AnswerClient):
    """Use the shared cache and accounting without constructing an SDK client. `via` is the transport whose saved
    replies it reads and writes."""

    def __init__(self, model, cache_dir, transport, *, effort=DEFAULT_EFFORT, max_tokens=DEFAULT_MAX_TOKENS, fresh=False, via="api"):
        client = SimpleNamespace(messages=SimpleNamespace(parse=transport), transport=answer_transport(via))
        super().__init__(model, cache_dir, effort=effort, max_tokens=max_tokens, fresh=fresh, client=client)


async def _stand_in_reply(*, system, messages, max_tokens, **request):
    """What the stand-in "model" returns: a fixed text citing the first two passages it was shown."""
    user = messages[0]["content"]
    labels = re.findall(r"^\[(P\d+)\] ", user, flags=re.MULTILINE)
    reply = Answer(answer="[stand-in] No model was asked. This text is not an answer to the question.",
                   explanation="[stand-in] The citations are the first passages shown, whatever they say.",
                   citations=labels[:2])
    usage = SimpleNamespace(input_tokens=estimate_tokens(system + user), output_tokens=estimate_tokens(reply.model_dump_json()))
    return SimpleNamespace(stop_reason="end_turn", stop_details=None, parsed_output=reply, usage=usage)


async def _no_call(**request):
    raise NotCached("no saved reply for this request")


def stand_in_client(cache_dir, **options):
    return _Offline(STAND_IN_MODEL, cache_dir, _stand_in_reply, **options)


def replay_client(model, cache_dir, transport="api", **options):
    """Saved replies of `model` made through `transport` only."""
    return _Offline(model, cache_dir, _no_call, via=transport, **options)


def _real_model(model):
    from engine.extraction import claude_code

    if claude_code.selected():
        raise ValueError("CROSSHOLD_LLM_TRANSPORT=claude-code applies to extraction only. Unset it for generation; to answer "
                         "through claude -p, set CROSSHOLD_ANSWER_TRANSPORT=claude-code (or --transport claude-code) instead")
    if model not in PRICES:
        raise ValueError(f"no list price for {model!r} in engine/extraction/llm.py, so a spending cap cannot be enforced")


def api_client(model, cache_dir, **options):
    """The real client. It can spend money, and constructing it reads credentials from the environment."""
    _real_model(model)
    return AnswerClient(model, cache_dir, **options)


def claude_code_client(model, cache_dir, **options):
    """The real model through `claude -p` on the subscription. Transient failures are asked again inside the
    transport: CROSSHOLD_CLAUDE_RETRIES more times (default 4), waiting from CROSSHOLD_CLAUDE_BACKOFF_S seconds
    (default 5) doubling up to CROSSHOLD_CLAUDE_MAX_BACKOFF_S (default 120), with jitter. No SDK client is built."""
    from engine.extraction.claude_code import ClaudeCodeClient

    _real_model(model)
    env = os.environ
    client = ClaudeCodeClient(int(env.get("CROSSHOLD_CLAUDE_RETRIES") or 4), base_delay=float(env.get("CROSSHOLD_CLAUDE_BACKOFF_S") or 5),
                              max_delay=float(env.get("CROSSHOLD_CLAUDE_MAX_BACKOFF_S") or 120))
    return AnswerClient(model, cache_dir, client=client, **options)


# ---- generation ----

def cost_usd(model, input_tokens, output_tokens):
    """List-price cost of one call, with llm.py's prices. A model without a price costs 0 here."""
    price_in, price_out = PRICES.get(model, (0.0, 0.0))
    return round((input_tokens * price_in + output_tokens * price_out) / 1e6, 6)


class Generator:
    """Answers questions from retrieved passages, the same way for every arm.

    client:  a client from this module (llm.py's interface).
    corpus:  {passage_id: passage}. Text and headers come from here, so every arm reads identical text.
    budget:  a Budget, required in practice whenever `client` can make paid calls.
    """

    def __init__(self, client, corpus=None, *, context_budget=DEFAULT_CONTEXT_BUDGET, budget=None, count=estimate_tokens):
        self.client, self.corpus, self.context_budget, self.budget, self.count = client, corpus, context_budget, budget, count

    @property
    def stand_in(self):
        return self.client.model == STAND_IN_MODEL

    @property
    def transport(self):
        return STAND_IN_TRANSPORT if self.stand_in else getattr(self.client, "transport", "api")

    def _saved(self, user):
        """Where llm.py keeps the reply to this request. Reads its cache layout: see README.md."""
        key = self.client._key(SYSTEM_PROMPT, user, Answer)
        return self.client.cache_dir / key[:2] / f"{key}.json"

    async def answer(self, question, retrieval, arm, *, dataset, question_id=None):
        """The answer record for one question (contracts/README.md section 4)."""
        return (await self.answer_with_details(question, retrieval, arm, dataset=dataset, question_id=question_id))[0]

    async def answer_with_details(self, question, retrieval, arm, *, dataset, question_id=None):
        """(record, details). details: was the reply read from disk, which cited labels were dropped
        because they name no shown passage, and how many passages the model was shown."""
        if dataset == "finrate" and "window_version" in retrieval:
            from engine.hybrid.finrate_windows import resolve, validate

            validate(dataset, retrieval["window_version"])
            passages = resolve(retrieval, self.corpus, self.context_budget)
        else:
            passages = resolve_passages(retrieval, self.corpus)
        user, shown = build_context(question, passages, self.context_budget, self.count)
        saved = self._saved(user)
        from_disk = saved.exists() and not self.client.fresh
        worst = 0.0
        if not from_disk and self.budget is not None:
            # Through claude -p this is an estimate, not a bound: it ignores max_tokens and adds its own input.
            worst = cost_usd(self.client.model, len((SYSTEM_PROMPT + user).encode()) + PROMPT_OVERHEAD_TOKENS,
                             self.client.max_tokens)  # at most one token per byte of prompt, and a full reply
            self.budget.reserve(worst)
        try:
            reply = await self.client.generate(system=SYSTEM_PROMPT, user=user, output=Answer)
        except NotCached:
            raise
        except BaseException:
            if worst and self.transport == "claude-code":
                # claude -p bills nothing: the cap there is on list-price-equivalent tokens, and a failed call's tokens
                # are unknown. Counting each failure at its worst case would let a burst of throttled calls use up the cap
                # and stop a run that spent nothing, so a failure gives its reservation back.
                self.budget.release(worst)
            elif worst:  # the call was made and may have been billed, but its usage is unknown: count the worst case
                self.budget.settle(worst, worst)
            raise
        meta = json.loads(saved.read_text())
        usage, cost = meta["usage"], cost_usd(self.client.model, meta["usage"]["input_tokens"], meta["usage"]["output_tokens"])
        if worst:
            self.budget.settle(worst, cost)
        citations, dropped = [], []
        for cited in reply.citations:
            label = cited.strip().strip("[]").upper()
            passage_id = shown.get(label) or (cited if cited in shown.values() else None)
            if passage_id is None:
                dropped.append(cited)
            elif passage_id not in citations:
                citations.append(passage_id)
        record = {"question_id": question_id, "dataset": dataset, "arm": arm,
                  "answer": reply.answer, "explanation": reply.explanation, "citations": citations,
                  "passage_ids": list(retrieval["passage_ids"]), "graph_paths": list(retrieval.get("graph_paths") or []),
                  "cost_usd": cost, "latency_ms": round(retrieval.get("retrieval_ms") or 0) + round(meta["seconds"] * 1000),
                  "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
                  "model": self.client.model, "transport": self.transport}
        if dataset == "finrate" and "window_version" in retrieval:
            audit = dict(zip(record["passage_ids"], retrieval["window_ids"], strict=True))
            record.update(window_version=retrieval["window_version"], window_ids=retrieval["window_ids"],
                          citation_window_ids=[audit[p] for p in citations])
        return record, {"from_disk": from_disk, "dropped_citations": dropped, "passages_shown": len(shown)}
