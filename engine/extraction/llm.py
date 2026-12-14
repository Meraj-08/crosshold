"""Model client for SelfGraph extraction: cached, token-counted, Anthropic SDK.

SelfGraph reports neither token usage nor caches calls, and `make eval` must rerun from
saved model responses. This client implements SelfGraph's LLMClient protocol
(`generate(system=, user=, output=)`), stores successful replies on disk keyed by the full
request, and appends one usage record per response with known usage.

Credentials come from the environment (`ant auth login` or ANTHROPIC_API_KEY). None are read here.
Without a `client` this always builds the Anthropic SDK client; nothing here reads CROSSHOLD_LLM_TRANSPORT.
The extraction pilot passes engine/extraction/claude_code.py's client when CROSSHOLD_LLM_TRANSPORT=claude-code
(headless Claude Code on the signed-in subscription). Usage rows and saved replies record the transport:
"api", or the client's own `transport` ("claude-code").
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

# List price in USD per million tokens (input, output) for prompts up to 100K tokens.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


class Refused(RuntimeError):
    """The model declined the request (stop_reason == "refusal")."""


class CachedAnthropic:
    def __init__(
        self,
        model: str,
        cache_dir: str | Path,
        *,
        effort: str = "low",
        max_tokens: int = 8000,
        concurrency: int = 8,
        fresh: bool = False,
        client=None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.fresh = fresh
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.usage_log = self.cache_dir / "usage.jsonl"
        self._client = client if client is not None else anthropic.AsyncAnthropic(max_retries=0)
        self.transport = getattr(self._client, "transport", "api")
        self._budgeted = False
        self._usage_unknown = False
        self._gate = asyncio.Semaphore(concurrency)
        self._log_lock = asyncio.Lock()

    def _key(self, system: str, user: str, output: type[BaseModel]) -> str:
        blob = json.dumps(
            [self.model, self.effort, system, user, output.model_json_schema()], sort_keys=True
        )
        return hashlib.sha256(blob.encode()).hexdigest()

    async def _record(self, key: str, task: str, usage: dict, seconds: float, cached: bool) -> None:
        price_in, price_out = PRICES.get(self.model, (0.0, 0.0))
        row = {
            "key": key,
            "task": task,
            "model": self.model,
            "cached": cached,
            "transport": getattr(self, "transport", "api"),
            "seconds": round(seconds, 3),
            **usage,
            "cost_usd": round(
                (usage["input_tokens"] * price_in + usage["output_tokens"] * price_out) / 1e6, 6
            ),
        }
        async with self._log_lock:
            with self.usage_log.open("a") as f:
                f.write(json.dumps(row) + "\n")

    async def generate(self, *, system: str, user: str, output: type[T]) -> T:
        key = self._key(system, user, output)
        path = self.cache_dir / key[:2] / f"{key}.json"
        if path.exists() and not self.fresh:
            saved = json.loads(path.read_text())
            await self._record(key, output.__name__, saved["usage"], 0.0, cached=True)
            return output.model_validate(saved["parsed"])

        async with self._gate:
            # Recheck inside the gate so queued calls cannot bypass a failed request.
            if self._budgeted and self._usage_unknown:
                raise RuntimeError("previous request has unknown usage")
            try:
                started = time.monotonic()
                response = await self._client.messages.parse(
                    model=self.model,
                    max_tokens=self.max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                    output_format=output,
                    output_config={"effort": self.effort},
                )
                seconds = time.monotonic() - started
                usage = {
                    "input_tokens": response.usage.input_tokens,
                    "output_tokens": response.usage.output_tokens,
                }
                await self._record(key, output.__name__, usage, seconds, cached=False)
            except BaseException:
                # Includes cancellation and failures writing the accounting record.
                self._usage_unknown = True
                raise

        if response.stop_reason == "refusal":
            raise Refused(f"{output.__name__}: model declined ({response.stop_details})")
        if response.stop_reason == "max_tokens":
            raise RuntimeError(f"{output.__name__}: reply cut off at max_tokens={self.max_tokens}")

        parsed = response.parsed_output
        if parsed is None:
            raise RuntimeError(f"{output.__name__}: missing parsed output")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"parsed": parsed.model_dump(mode="json"), "usage": usage, "seconds": seconds,
                                  "transport": self.transport}))
        os.replace(tmp, path)
        return parsed


def usage_summary(cache_dir: str | Path, *, cached: bool | None = False) -> dict:
    """Totals from usage.jsonl. cached=False counts paid calls only; None counts all."""
    total = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "seconds": 0.0}
    log = Path(cache_dir) / "usage.jsonl"
    if not log.exists():
        return total
    for line in log.read_text().splitlines():
        row = json.loads(line)
        if cached is not None and row["cached"] != cached:
            continue
        total["calls"] += 1
        for k in ("input_tokens", "output_tokens", "cost_usd", "seconds"):
            total[k] += row[k]
    total["cost_usd"] = round(total["cost_usd"], 6)
    total["seconds"] = round(total["seconds"], 1)
    return total
