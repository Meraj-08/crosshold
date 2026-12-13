"""Hard spending cap around the cached model client.

Before each call that is not already cached, the client reserves the call's worst case:
input estimated generously from characters (CHARS_PER_TOKEN, plus a fixed overhead) and the full
max_tokens of output. A call runs only if

    spent so far + reserved by calls in flight + this call's worst case <= cap

so the run stops *before* it could exceed the cap, also with calls running concurrently. Once a
call is refused, every later call is refused too. Spend is read from the client's usage log
(uncached rows written since this client was created), priced at list price.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from engine.extraction.extractor import BudgetStop
from engine.extraction.llm import PRICES, CachedAnthropic

T = TypeVar("T", bound=BaseModel)

CHARS_PER_TOKEN = 3.0  # Claude averages about 3.5-4 characters per token on filing prose; 3 is the safe side
OVERHEAD_TOKENS = 1000  # structured-output instructions the API adds to the prompt


def price(model: str) -> tuple[float, float]:
    if model not in PRICES:
        raise ValueError(f"no list price for {model!r} in engine/extraction/llm.py; cannot enforce a cap")
    return PRICES[model]


class BudgetedClient:
    """SelfGraph LLMClient that wraps CachedAnthropic and enforces a hard cap in USD."""

    def __init__(self, inner: CachedAnthropic, cap_usd: float, *, price_as: str | None = None) -> None:
        if cap_usd < 0:
            raise ValueError("cap must be zero or more")
        self.inner = inner
        self.cap = float(cap_usd)
        self.price_model = price_as or inner.model
        self.price_in, self.price_out = price(self.price_model)
        self.stopped = False
        self._reserved = 0.0
        self._spent = 0.0
        self._lock = asyncio.Lock()
        log = inner.usage_log
        self.log_offset = log.stat().st_size if log.exists() else 0
        self._pos = self.log_offset

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.price_in + output_tokens * self.price_out) / 1e6

    def worst_case(self, system: str, user: str, output: type[BaseModel]) -> float:
        schema = json.dumps(output.model_json_schema())
        tokens_in = (len(system) + len(user) + len(schema)) / CHARS_PER_TOKEN + OVERHEAD_TOKENS
        return self.cost(int(tokens_in) + 1, self.inner.max_tokens)

    def spent(self) -> float:
        """Paid spend since this client was created, from the usage log."""
        log = self.inner.usage_log
        if log.exists():
            with log.open("rb") as f:
                f.seek(self._pos)
                chunk = f.read()
            complete = chunk[: chunk.rfind(b"\n") + 1]
            self._pos += len(complete)
            for line in complete.decode().splitlines():
                row = json.loads(line)
                if not row["cached"]:
                    self._spent += self.cost(row["input_tokens"], row["output_tokens"])
        return self._spent

    def _cached(self, system: str, user: str, output: type[BaseModel]) -> bool:
        key = self.inner._key(system, user, output)
        return not self.inner.fresh and (self.inner.cache_dir / key[:2] / f"{key}.json").exists()

    async def generate(self, *, system: str, user: str, output: type[T]) -> T:
        if self._cached(system, user, output):
            return await self.inner.generate(system=system, user=user, output=output)
        need = self.worst_case(system, user, output)
        async with self._lock:
            committed = self.spent() + self._reserved
            if self.stopped or committed + need > self.cap:
                self.stopped = True
                raise BudgetStop(
                    f"cap ${self.cap:.2f}: spent+in flight ${committed:.4f}, next call up to ${need:.4f}"
                )
            self._reserved += need
        try:
            return await self.inner.generate(system=system, user=user, output=output)
        finally:
            async with self._lock:
                self._reserved -= need


def usage_rows(log: Path, offset: int = 0) -> list[dict]:
    """Usage records written at or after a byte offset of the log."""
    if not log.exists():
        return []
    with log.open("rb") as f:
        f.seek(offset)
        data = f.read().decode()
    return [json.loads(line) for line in data.splitlines() if line.strip()]
