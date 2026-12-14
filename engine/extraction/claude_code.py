"""A transport for CachedAnthropic that runs each request through headless Claude Code (`claude -p`).

Selected with CROSSHOLD_LLM_TRANSPORT=claude-code for extraction (engine/extraction/pilot.py passes it to CachedAnthropic),
and separately with CROSSHOLD_ANSWER_TRANSPORT=claude-code for answer generation (engine/generation/generate.py), which
refuses the extraction variable. It bills the signed-in Claude subscription instead of an API key,
so no ANTHROPIC_API_KEY is needed; ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN are removed from the child's environment
so a key set in the shell is never billed. Everything above the transport is unchanged: the cache key (model, effort,
system prompt, user text, output schema), the saved replies, the usage log, the budget cap and the reports. Costs
in those reports are list-price equivalents of the tokens used, not charges.

Each request is one `claude -p` process with:
  --model <model> --effort <effort>        the same model and effort the API path would use
  --system-prompt <system>                 replaces Claude Code's own system prompt
  --tools ""  --strict-mcp-config  --setting-sources ""   no tools, no MCP servers, no project or user settings
  --json-schema <output schema>            structured output, validated against the pydantic model
  --no-session-persistence --output-format json
The user text goes on stdin.

Not --bare: bare mode skips keychain reads, which is where the subscription login is kept.

claude -p has no output limit: max_tokens is not passed on, so a call is not bounded by it. It also adds its own
scaffolding to every request, so its input token counts are higher than the API's for the same prompt.

Retries: ClaudeCodeClient(retries=N) asks again, up to N more times, after a transient failure (rate limit, 429,
overloaded, 529, 5xx, timeout, usage limit), waiting base * 2**attempt seconds (at most `max_delay`) times a random
factor in [0.5, 1). Anything else (a reply that does not match the schema, an unknown error) is raised at once, and a
refusal is returned as a reply for CachedAnthropic to raise. The default is no retry, as extraction has always run.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel, ValidationError

TIMEOUT_S = float(os.environ.get("CROSSHOLD_CLAUDE_TIMEOUT", "600"))
# With either of these set, claude -p bills the API key instead of the subscription: the child never sees them.
API_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


class ClaudeCodeError(RuntimeError):
    """`transient`: worth asking again later. `kind`: "usage_limit", "rate_limit", "overloaded", "timeout", "server"
    for transient errors, None otherwise."""

    def __init__(self, message, *, kind=None):
        super().__init__(message)
        self.kind = kind
        self.transient = kind is not None


# Checked in this order against the error text (JSON result, API status, stderr), lower-cased.
TRANSIENT = [("usage_limit", re.compile(r"usage limit|limit reached|limit will reset|resets? at|out of (extra )?usage")),
             ("rate_limit", re.compile(r"rate.?limit|\b429\b|too many requests")),
             ("overloaded", re.compile(r"overloaded|\b529\b")),
             ("timeout", re.compile(r"timed? ?out|timeout")),
             ("server", re.compile(r"\b50[0234]\b|internal server error|bad gateway|service unavailable|econnreset|socket hang up|network error"))]


def classify(text: str) -> str | None:
    text = text.lower()
    return next((kind for kind, pattern in TRANSIENT if pattern.search(text)), None)


@dataclass
class _Usage:
    input_tokens: int
    output_tokens: int


class _Messages:
    def __init__(self, retries=0, *, base_delay=5.0, max_delay=120.0, sleep=asyncio.sleep):
        self.retries, self.base_delay, self.max_delay, self.sleep = retries, base_delay, max_delay, sleep
        self.attempts = 0  # claude -p processes started, all calls together

    async def parse(self, **request):
        for attempt in range(self.retries + 1):
            try:
                return await self._once(**request)
            except ClaudeCodeError as e:
                if not e.transient or attempt == self.retries:
                    raise
                await self.sleep(min(self.max_delay, self.base_delay * 2 ** attempt) * random.uniform(0.5, 1.0))

    async def _once(self, *, model, max_tokens, system, messages, output_format, output_config=None):  # noqa: ARG002
        self.attempts += 1
        user = "\n\n".join(m["content"] for m in messages if m["role"] == "user")
        schema = json.dumps(output_format.model_json_schema())
        args = [os.environ.get("CROSSHOLD_CLAUDE_BIN", "claude"), "-p", "--model", model, "--system-prompt", system, "--tools", "", "--strict-mcp-config",
                "--setting-sources", "", "--no-session-persistence", "--output-format", "json", "--json-schema", schema]
        effort = (output_config or {}).get("effort")
        if effort:
            args += ["--effort", effort]
        with tempfile.TemporaryDirectory() as cwd:  # an empty directory: no CLAUDE.md or project files are picked up
            # The prompt is read from a file, not a pipe: claude gives up on stdin that is silent for 3 s, which
            # happens when the event loop is busy (many calls at once, retrieval in the same process).
            prompt = Path(cwd) / ".prompt"
            prompt.write_text(user)
            with prompt.open("rb") as stdin:
                env = {k: v for k, v in os.environ.items() if k not in API_CREDENTIALS}
                proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, stdin=stdin, env=env,
                                                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                try:
                    out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_S)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
                    raise ClaudeCodeError(f"claude -p timed out after {TIMEOUT_S:.0f} s", kind="timeout")
        if proc.returncode != 0 and not out:
            text = f"claude -p exited {proc.returncode}: {err.decode(errors='replace')[-400:]}"
            raise ClaudeCodeError(text, kind=classify(text))
        try:
            reply = json.loads(out)
        except ValueError:
            text = f"claude -p returned no JSON: {out.decode(errors='replace')[-400:]} {err.decode(errors='replace')[-400:]}"
            raise ClaudeCodeError(text, kind=classify(text))
        if reply.get("is_error"):
            text = f"claude -p: {reply.get('subtype')} {reply.get('api_error_status')} {str(reply.get('result'))[:300]}"
            raise ClaudeCodeError(text, kind=classify(text))
        usage = reply.get("usage") or {}
        tokens_in = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        structured = reply.get("structured_output")
        if structured is None and isinstance(reply.get("result"), str):
            try:
                structured = json.loads(reply["result"])
            except ValueError:
                structured = None
        parsed = None
        if structured is not None:
            try:
                parsed = output_format.model_validate(structured)
            except ValidationError as e:
                raise ClaudeCodeError(f"structured output does not match {output_format.__name__}: {e}") from e
        stop = "refusal" if reply.get("stop_reason") == "refusal" else "max_tokens" if reply.get("stop_reason") == "max_tokens" else "end_turn"
        return SimpleNamespace(usage=_Usage(tokens_in, int(usage.get("output_tokens") or 0)), stop_reason=stop,
                               stop_details=reply.get("result"), parsed_output=parsed)


class ClaudeCodeClient:
    """Stands in for anthropic.AsyncAnthropic where CachedAnthropic uses it: only messages.parse."""

    transport = "claude-code"

    def __init__(self, retries: int = 0, **backoff) -> None:
        self.messages = _Messages(retries, **backoff)


def selected() -> bool:
    return os.environ.get("CROSSHOLD_LLM_TRANSPORT") == "claude-code"

