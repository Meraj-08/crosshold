"""The Claude Code transport, against a fake `claude` executable: no subscription or network is used."""
import asyncio
import json
import os
import stat
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from pydantic import BaseModel

from engine.extraction.claude_code import ClaudeCodeClient, ClaudeCodeError
from engine.extraction.llm import CachedAnthropic
from engine.extraction.pilot import build_client


class Facts(BaseModel):
    owner: str
    percent: float


def fake_claude(tmp: Path, reply: dict, code: int = 0) -> Path:
    """A `claude` that records its arguments, stdin, directory and environment, then prints `reply`."""
    log = tmp / "calls.jsonl"
    script = tmp / "claude"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps({{'argv': sys.argv[1:], 'stdin': sys.stdin.read(), 'cwd': os.getcwd(), 'env': dict(os.environ)}}) + '\\n')\n"
        f"print({json.dumps(json.dumps(reply))})\n"
        f"sys.exit({code})\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


OK = {"type": "result", "is_error": False, "stop_reason": "end_turn", "result": "",
      "structured_output": {"owner": "Chevron", "percent": 36.4},
      "usage": {"input_tokens": 2, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 50, "output_tokens": 40}}


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


def calls(tmp):
    return [json.loads(line) for line in (tmp / "calls.jsonl").read_text().splitlines()]


def test_request_shape_and_reply(tmp):
    with mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(tmp, OK))}):
        r = asyncio.run(ClaudeCodeClient().messages.parse(
            model="claude-sonnet-5-5", max_tokens=100, system="SYS", messages=[{"role": "user", "content": "TEXT"}],
            output_format=Facts, output_config={"effort": "low"}))
    assert r.parsed_output == Facts(owner="Chevron", percent=36.4)
    assert (r.usage.input_tokens, r.usage.output_tokens, r.stop_reason) == (1052, 40, "end_turn")
    [call] = calls(tmp)
    argv = call["argv"]
    assert call["stdin"] == "TEXT"
    for flag, value in (("--model", "claude-sonnet-5-5"), ("--system-prompt", "SYS"), ("--tools", ""), ("--setting-sources", ""),
                        ("--effort", "low"), ("--output-format", "json")):
        assert argv[argv.index(flag) + 1] == value
    assert json.loads(argv[argv.index("--json-schema") + 1]) == Facts.model_json_schema()
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv and "--bare" not in argv


def test_api_credentials_never_reach_claude(tmp):
    env = {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(tmp, OK)), "ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_AUTH_TOKEN": "tok-test",
           "CROSSHOLD_MARKER": "kept"}
    with mock.patch.dict(os.environ, env):
        asyncio.run(ClaudeCodeClient().messages.parse(model="m", max_tokens=1, system="s",
                                                      messages=[{"role": "user", "content": "u"}], output_format=Facts))
        assert os.environ["ANTHROPIC_API_KEY"] == "sk-test"  # the parent's environment is left alone
    [call] = calls(tmp)
    assert "ANTHROPIC_API_KEY" not in call["env"] and "ANTHROPIC_AUTH_TOKEN" not in call["env"]
    assert call["env"]["CROSSHOLD_MARKER"] == "kept"


def test_a_slow_claude_is_killed_and_reaped(tmp):
    script = tmp / "slow"
    script.write_text("#!/bin/sh\nexec sleep 30\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    with mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(script)}), mock.patch("engine.extraction.claude_code.TIMEOUT_S", 0.3):
        with pytest.raises(ClaudeCodeError, match="timed out"):
            asyncio.run(ClaudeCodeClient().messages.parse(model="m", max_tokens=1, system="s",
                                                          messages=[{"role": "user", "content": "u"}], output_format=Facts))


def test_errors_are_raised(tmp):
    with mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(tmp, {**OK, "is_error": True, "subtype": "error"}))}):
        with pytest.raises(ClaudeCodeError):
            asyncio.run(ClaudeCodeClient().messages.parse(model="m", max_tokens=1, system="s",
                                                          messages=[{"role": "user", "content": "u"}], output_format=Facts))
    with mock.patch.dict(os.environ, {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(tmp, {**OK, "structured_output": {"owner": 1}}))}):
        with pytest.raises(ClaudeCodeError):
            asyncio.run(ClaudeCodeClient().messages.parse(model="m", max_tokens=1, system="s",
                                                          messages=[{"role": "user", "content": "u"}], output_format=Facts))


def test_selected_by_environment_and_cached_like_the_api(tmp):
    """Built the way the extraction pilot builds its real-api client."""
    env = {"CROSSHOLD_CLAUDE_BIN": str(fake_claude(tmp, OK)), "CROSSHOLD_LLM_TRANSPORT": "claude-code"}
    args = SimpleNamespace(cache_dir=str(tmp / "cache"), dataset="fm", real_api=True, model="claude-sonnet-5-5", effort="low",
                           max_tokens=100, concurrency=2, max_usd=1.0)
    with mock.patch.dict(os.environ, env), mock.patch("anthropic.AsyncAnthropic", side_effect=AssertionError("API client built")):
        client = build_client(args).inner
        first = asyncio.run(client.generate(system="SYS", user="TEXT", output=Facts))
        [saved] = (tmp / "cache" / "claude-sonnet-5-5").glob("*/*.json")
        assert json.loads(saved.read_text())["transport"] == "claude-code"
        second = asyncio.run(client.generate(system="SYS", user="TEXT", output=Facts))
        old = json.loads(saved.read_text())
        del old["transport"]                      # a reply saved before the field existed still reads
        saved.write_text(json.dumps(old))
        third = asyncio.run(client.generate(system="SYS", user="TEXT", output=Facts))
    assert first == second == third == Facts(owner="Chevron", percent=36.4)
    assert len(calls(tmp)) == 1  # the later replies came from the cache
    rows = [json.loads(line) for line in (tmp / "cache" / "claude-sonnet-5-5" / "usage.jsonl").read_text().splitlines()]
    assert [(r["transport"], r["cached"]) for r in rows] == [("claude-code", False), ("claude-code", True), ("claude-code", True)]


def test_a_plain_client_ignores_the_variable(tmp):
    api = SimpleNamespace(messages=None)
    with mock.patch.dict(os.environ, {"CROSSHOLD_LLM_TRANSPORT": "claude-code"}), \
            mock.patch("anthropic.AsyncAnthropic", return_value=api) as built:
        client = CachedAnthropic("claude-sonnet-5-5", tmp / "cache")
    built.assert_called_once_with(max_retries=0)
    assert (client._client, client.transport) == (api, "api")
