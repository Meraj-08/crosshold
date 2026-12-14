"""Subscription transport for the evaluator. Never fall back to an API key or another model."""
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path


SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["label", "score", "reason"],
    "properties": {
        "label": {"type": "string", "enum": ["Correct", "Partial", "Incorrect"]},
        "score": {"type": "integer", "minimum": 0, "maximum": 10},
        "reason": {"type": "string", "minLength": 1, "maxLength": 240},
    },
}
DISABLED = ("shell_tool", "unified_exec", "shell_snapshot", "multi_agent", "apps", "plugins",
            "hooks", "view_image", "image_generation", "sleep_tool", "tool_search")


class RateLimited(RuntimeError):
    pass


def invoke(args, **kwargs):
    try:
        if "input" not in kwargs:
            kwargs["stdin"] = subprocess.DEVNULL
        return subprocess.run(args, capture_output=True, **kwargs)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Codex timed out. Resume from the judge cache.") from None


class Codex:
    transport = "codex"
    billing = "subscription"
    reserve = Decimal(0)

    def __init__(self, model, workers=2):
        if not 1 <= workers <= 4:
            raise ValueError("Use 1 to 4 Codex workers")
        self.name = model
        self.workers = workers
        self.binary = shutil.which("codex") or str(Path.home() / ".local/bin/codex")
        self.env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG", "CODEX_HOME") if k in os.environ}
        self.lock = threading.Lock()
        self.ready = 0.0
        self.checked = False

    def check_login(self):
        with self.lock:
            if self.checked:
                return
            result = invoke([self.binary, "login", "status"], env=self.env, timeout=20)
            if result.returncode or b"Logged in using ChatGPT" not in result.stdout + result.stderr:
                raise RuntimeError("Codex needs ChatGPT login. Run codex login and check codex login status.")
            self.checked = True

    def reply(self, prompt, item):
        self.check_login()
        for attempt in range(4):
            while (remaining := self.ready - time.monotonic()) > 0:
                time.sleep(remaining)
            try:
                return self._exec(prompt, item)
            except RateLimited:
                if attempt == 3:
                    raise
                with self.lock:
                    self.ready = max(self.ready, time.monotonic() + 15 * 2 ** attempt + random.random())

    def _exec(self, prompt, item):
        text = prompt + "\n\n" + json.dumps(item)
        return self._request(text, SCHEMA)

    def prompt_once(self, prompt, instructions, schema):
        """Send a rendered user message verbatim on stdin. Propagate limits without retrying."""
        self.check_login()
        return self._request(instructions, schema, prompt.encode())

    def _request(self, text, output_schema, message=None):
        if len(text.encode()) + len(message or b"") > 128000:
            raise ValueError("Judge request exceeds 128,000 bytes")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            instructions = folder / "rubric.txt"
            instructions.write_text(text)
            schema = folder / "schema.json"
            schema.write_text(json.dumps(output_schema))
            output = folder / "verdict.json"
            args = [self.binary, "exec", "-m", self.name, "--sandbox", "read-only", "--ephemeral",
                    "--skip-git-repo-check", "--ignore-user-config", "--json",
                    "-c", 'approval_policy="never"', "-c", 'forced_login_method="chatgpt"',
                    "-c", 'web_search="disabled"', "-c", 'project_doc_max_bytes=0',
                    "-c", "features.skip_host_skill_discovery=true", "-c", "suppress_unstable_features_warning=true",
                    "-c", "model_instructions_file=" + json.dumps(str(instructions)),
                    "--output-schema", str(schema), "-o", str(output)]
            for feature in DISABLED:
                args.extend(["--disable", feature])
            if message is None:
                args.append("Apply the supplied grading rubric to its JSON data. Return only the verdict. Do not use tools.")
            else:
                args.append("-")
            proc = invoke(args, cwd=tmp, env=self.env, timeout=180,
                          **({"input": message} if message is not None else {}))
            if proc.returncode:
                error = (proc.stderr + proc.stdout).lower()
                if b"model_not_found" in error:
                    raise RuntimeError(f"Codex ChatGPT login does not support {self.name}. No fallback attempted.")
                if b"usage limit" in error or b"usage_limit" in error:
                    raise RuntimeError("Codex subscription limit reached. Resume after the quota resets.")
                if re.search(rb'\b429\b|rate[ _-]limit', error):
                    raise RateLimited("Codex rate limited. Resume later from the cache.")
                raise RuntimeError(f"Codex failed for {self.name} (exit {proc.returncode}). Check model access and login.")
            usage = None
            for line in proc.stdout.splitlines():
                event = json.loads(line)
                if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                    raise RuntimeError("Invalid Codex event")
                if event.get("model", self.name) != self.name:
                    raise RuntimeError("Codex reported a different model")
                if event["type"] in ("turn.failed", "error"):
                    raise RuntimeError("Codex turn failed")
                if event.get("item", {}).get("type") not in (None, "agent_message", "reasoning"):
                    raise RuntimeError("Unexpected Codex tool event")
                if event["type"] == "turn.completed":
                    usage = event.get("usage")
            if (not isinstance(usage, dict) or not output.is_file()
                    or any(type(usage.get(k)) is not int or usage[k] < 0 for k in ("input_tokens", "output_tokens"))):
                raise RuntimeError("Codex did not return a complete verdict and usage")
            return output.read_text(), usage["input_tokens"], usage["output_tokens"], Decimal(0)
