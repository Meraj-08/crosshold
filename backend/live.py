"""Live serving mode: /ask answers any typed question with the frozen hybrid arm and claude-sonnet-5-5 through the
Anthropic API. Selected with CROSSHOLD_MODE=live (backend/app.py). Routes: GET /health, POST /ask. Nothing else.

What runs (the freeze-fmqa-v2 configuration, unchanged):
  retrieval   engine.hybrid.arms:hybrid on the graph in CROSSHOLD_STORE (namespace CROSSHOLD_NAMESPACE) and the vector
              index under CROSSHOLD_ROOT, top 10 passages, 6,000-token context budget
  answer      engine.generation Generator, its fixed system prompt and answer schema, effort "low", max output tokens
              8,000 (the run's own settings). The question only ever goes into the user message: no tools, and the
              system prompt cannot be changed by a request.

Guards:
  spend       a daily ledger (UTC day) persisted in CROSSHOLD_LEDGER. Each model call reserves its worst-case cost
              before it is made and settles to its real cost after, so the day's spend cannot pass
              CROSSHOLD_DAILY_CAP_USD (default 10). A failed call counts its worst case. When the next call could pass
              the cap, /ask answers status "capped" without calling the model.
  rate        per client IP: CROSSHOLD_RATE_PER_MIN (default 5) and CROSSHOLD_RATE_PER_DAY (default 30) requests.
              Only behind an isolated proxy that controls the last address set CROSSHOLD_TRUST_PROXY=1: the last X-Forwarded-For entry, which the platform's proxy
              appends, is used, so a client cannot choose its own address.
  load        at most CROSSHOLD_CONCURRENCY (default 2) questions in flight, graph retrieval one at a time; a request
              beyond that gets status "busy" at once. CROSSHOLD_TIMEOUT_S (default 120) per question.
  input       1 to 500 characters of question text; nothing else in the body is read.

Every refusal is JSON with "status" (warming, invalid, rate_limited, busy, capped, timeout, error) and
"fallback": true, so the frontend can show saved answers instead. Exception text is never returned and the API key is
read only by the Anthropic client, from ANTHROPIC_API_KEY; it is never logged or returned.

Text exposed (FinMultiHopQA corpus text is CC-BY-NC 4.0): the model's answer and explanation; for each cited passage a
snippet of at most 300 characters with its filing reference (company, form, fiscal year, page); the entity and relation
names on graph paths; passage ids. Never whole passages, questions or reference answers of the benchmark.
"""
import secrets
import ipaddress
import asyncio, datetime, json, logging, os, re, threading, time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from engine.generation.context import DEFAULT_CONTEXT_BUDGET
from engine.generation.generate import DEFAULT_MAX_TOKENS, Budget, BudgetExceeded, Generator, api_client

from .store import filing_reference

log = logging.getLogger("crosshold.live")

DATASET, ARM, MODEL = "finmultihopqa", "hybrid", "claude-sonnet-5-5"
RETRIEVE = "engine.hybrid.arms:hybrid"
TOP_K, CONTEXT_BUDGET, MAX_TOKENS = 10, DEFAULT_CONTEXT_BUDGET, DEFAULT_MAX_TOKENS
MAX_QUESTION_CHARS, SNIPPET_CHARS, MAX_SNIPPETS = 500, 300, 6
ORIGINS = ["https://crosshold.vercel.app"]
ORIGIN_REGEX = r"https://crosshold-[a-z0-9-]+-merajs-projects-c44c4827\.vercel\.app"  # this team's Vercel previews
LICENCE = {
    "corpus": "FinMultiHopQA (10-K filing passages), CC BY-NC 4.0: non-commercial use only, with attribution",
    "attribution": "Evidence snippets are excerpts of the companies' SEC 10-K filings as distributed in FinMultiHopQA.",
    "exposes": "the model's answer and explanation; for each cited passage a snippet of at most 300 characters with its "
               "filing reference; entity and relation names on graph paths; passage ids. Never whole passages, "
               "benchmark questions or reference answers.",
}


def utc_day():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


class DailyLedger:
    """The generator's reserve-then-settle Budget, capped per UTC day and persisted, so a restart keeps the day's
    spend. Unsettled reservations count as spent on recovery; a call that fails counts its worst case."""

    def __init__(self, path, max_usd, today=utc_day):
        self.current = Budget(max_usd)
        self.max_usd = self.current.max_usd
        self.path, self.today, self.lock = Path(path), today, threading.Lock()
        self.day = today()
        if self.path.is_file():
            saved = json.loads(self.path.read_text())
            if saved.get("day") == self.day:
                self.current.spent = float(saved["spent_usd"])
                self.current.paid_calls = int(saved["calls"])

    def _roll(self):
        today = self.today()
        if today != self.day:
            self.day, self.current = today, Budget(self.max_usd)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": self.day, "spent_usd": self.current.spent + self.current.reserved,
                                   "calls": self.current.paid_calls}))
        os.replace(tmp, self.path)

    def remaining(self):
        with self.lock:
            self._roll()
            return max(0.0, self.max_usd - self.current.spent - self.current.reserved)


class CallBudget:
    """One generator call holds its reservation-day budget even if another request rolls the ledger."""

    def __init__(self, ledger):
        self.ledger = ledger

    def reserve(self, usd):
        with self.ledger.lock:
            self.ledger._roll()
            self.budget = self.ledger.current
            self.budget.reserve(usd)
            try:
                self.ledger._save()
            except Exception:
                self.budget.release(usd)
                raise

    def _finish(self, reserved_usd, actual_usd):
        with self.ledger.lock:
            if actual_usd is None:
                self.budget.release(reserved_usd)
            else:
                self.budget.settle(reserved_usd, actual_usd)
            # Only the active day owns the persisted snapshot.
            if self.budget is self.ledger.current:
                self.ledger._save()

    def settle(self, reserved_usd, actual_usd):
        self._finish(reserved_usd, actual_usd)

    def release(self, reserved_usd):
        self._finish(reserved_usd, None)


class RateLimiter:
    def __init__(self, per_minute, per_day, now=time.monotonic, today=utc_day):
        self.per_minute, self.per_day, self.now, self.today = per_minute, per_day, now, today
        self.recent, self.daily, self.day, self.lock = {}, {}, today(), threading.Lock()

    def check(self, key):
        """None if the request may go ahead (and count it), else a message."""
        with self.lock:
            if self.today() != self.day:
                self.day, self.daily = self.today(), {}
            t = self.now()
            window = self.recent.setdefault(key, deque())
            while window and t - window[0] >= 60:
                window.popleft()
            if len(window) >= self.per_minute:
                return f"at most {self.per_minute} questions a minute; try again shortly"
            if self.daily.get(key, 0) >= self.per_day:
                return f"at most {self.per_day} questions a day from one address"
            window.append(t)
            self.daily[key] = self.daily.get(key, 0) + 1
            return None


WORD = re.compile(r"[A-Za-z0-9$%.]{3,}")


def snippet(text, focus, limit=SNIPPET_CHARS):
    """The sentence of `text` that shares most words with `focus`, cut to `limit` characters."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if len(s.strip()) > 20] or [(text or "").strip()]
    words = {w.lower() for w in WORD.findall(focus or "")}
    best = max(sentences, key=lambda s: len(words & {w.lower() for w in WORD.findall(s)}))
    best = re.sub(r"\s+", " ", best)
    if len(best) <= limit and best == " ".join((text or "").split()):
        return ""
    return best if len(best) <= limit else best[: limit - 1].rsplit(" ", 1)[0] + "…"


class LiveService:
    """Loads the corpus, retrieve function and model client once, warm, and answers questions within the guards."""

    def __init__(self, env=None, retrieve=None, client=None, corpus=None):
        env = os.environ if env is None else env
        self.env = env
        self.ledger = DailyLedger(env.get("CROSSHOLD_LEDGER") or (Path(env.get("CROSSHOLD_STATE") or ".cache/live") / "ledger.json"),
                                  float(env.get("CROSSHOLD_DAILY_CAP_USD") or 10))
        self.limiter = RateLimiter(int(env.get("CROSSHOLD_RATE_PER_MIN") or 5), int(env.get("CROSSHOLD_RATE_PER_DAY") or 30))
        self.slots = int(env.get("CROSSHOLD_CONCURRENCY") or 2)
        self.timeout = float(env.get("CROSSHOLD_TIMEOUT_S") or 120)
        self.trust_proxy = env.get("CROSSHOLD_TRUST_PROXY") == "1"
        self.in_flight, self.retrieval_lock = 0, threading.Lock()
        self.retrieve, self.client, self.corpus = retrieve, client, corpus
        self.ready, self.problem, self.started, self.warm_seconds = False, None, time.monotonic(), None

    # ---- startup ----

    def load(self):
        """Load and warm everything. Runs in a background thread so the port opens at once; /health says when ready."""
        try:
            if self.corpus is None:
                from engine.vector.index import corpus_path
                with open(corpus_path(DATASET)) as f:
                    self.corpus = {p["passage_id"]: p for p in map(json.loads, f) if p}
            if self.retrieve is None:
                from engine.generation.run import load_retrieve
                self.retrieve = load_retrieve(RETRIEVE)
            if self.client is None:
                if not self.env.get("ANTHROPIC_API_KEY"):
                    raise RuntimeError("no model key configured")
                cache = Path(self.env.get("CROSSHOLD_STATE") or ".cache/live") / "replies"
                self.client = api_client(MODEL, cache, max_tokens=MAX_TOKENS)
            self.retrieve("Which company reported higher total revenue, Chevron or ExxonMobil?", DATASET, TOP_K, CONTEXT_BUDGET)
            self.warm_seconds = round(time.monotonic() - self.started, 1)
            self.ready = True
            log.info("live mode ready in %.1f s", self.warm_seconds)
        except Exception as e:  # reported by /health as not ready; never the exception text with secrets
            self.problem = type(e).__name__
            missing = f" ({e.filename})" if isinstance(e, OSError) and e.filename else ""  # a path, never a secret
            log.error("live mode failed to start: %s%s", type(e).__name__, missing)

    # ---- requests ----

    def client_key(self, request):
        if self.env.get("CROSSHOLD_ORIGIN_HOST"):
            # The origin middleware authenticates cloudflared. Ignore user XFF.
            values = request.headers.getlist("cf-connecting-ip")
            if len(values) == 1:
                try:
                    return str(ipaddress.ip_address(values[0]))
                except ValueError:
                    pass
            return "unknown"
        if self.trust_proxy:
            forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
            if forwarded:
                return forwarded[-1]
        return request.client.host if request.client else "unknown"

    def health(self):
        remaining = self.ledger.remaining()
        return {"status": "ok" if self.ready else ("error" if self.problem else "warming"), "mode": "live",
                "ready": self.ready, "problem": self.problem, "warm_seconds": self.warm_seconds,
                "dataset": DATASET, "arm": ARM, "model": MODEL,
                "budget": {"day": "UTC", "cap_usd": self.ledger.max_usd, "remaining_usd": round(remaining, 1),
                           "exhausted": remaining < self.worst_case()},
                "limits": {"per_minute": self.limiter.per_minute, "per_day": self.limiter.per_day,
                           "concurrency": self.slots, "max_question_chars": MAX_QUESTION_CHARS,
                           "max_output_tokens": MAX_TOKENS, "timeout_s": self.timeout},
                "licence": LICENCE}

    def worst_case(self):
        """A full context and a full reply: what one call reserves, about."""
        from engine.generation.generate import PROMPT_OVERHEAD_TOKENS, cost_usd
        return cost_usd(MODEL, CONTEXT_BUDGET * 4 + PROMPT_OVERHEAD_TOKENS, MAX_TOKENS)

    def _retrieve(self, question, deadline, cancelled):
        with self.retrieval_lock:
            if cancelled.is_set() or time.monotonic() >= deadline:
                raise asyncio.TimeoutError
            return self.retrieve(question, DATASET, TOP_K, CONTEXT_BUDGET)

    async def answer(self, question, worker):
        retrieval = await asyncio.shield(worker)
        generator = Generator(self.client, self.corpus, context_budget=CONTEXT_BUDGET, budget=CallBudget(self.ledger))
        record, details = await generator.answer_with_details(question, retrieval, ARM, dataset=DATASET)
        return {**record, "cached": details["from_disk"]}

    def public(self, record, question):
        """The response: generated answer, citations with short attributed snippets, graph paths, cost and time."""
        focus = f"{question} {record['answer']}"
        generated = " ".join(f"{record['answer']} {record['explanation']}".casefold().split())
        for pid in set(record["passage_ids"]) | set(record["citations"]):
            source = " ".join(self.corpus.get(pid, {}).get("text", "").casefold().split())
            if source and source in generated:
                return refusal(502, "error", "the answer included a complete passage")
        evidence = []
        for pid in record["citations"][:MAX_SNIPPETS]:
            p = self.corpus.get(pid) or {}
            evidence.append({"passage_id": pid, "filing_reference": filing_reference(p) if p else None,
                             "snippet": snippet(p.get("text", ""), focus)})
        return {"status": "ok", "fallback": False, "dataset": DATASET, "arm": ARM, "model": MODEL,
                "cached": record["cached"], "question": question, "answer": record["answer"], "explanation": record["explanation"],
                "citations": record["citations"], "evidence": evidence,
                "retrieved": [{"passage_id": pid, "filing_reference": filing_reference(self.corpus[pid]) if pid in self.corpus else None}
                              for pid in record["passage_ids"]],
                "graph_paths": record["graph_paths"],
                "cost_usd": record["cost_usd"], "latency_ms": record["latency_ms"],
                "input_tokens": record["input_tokens"], "output_tokens": record["output_tokens"],
                "budget_remaining_usd": round(self.ledger.remaining(), 1), "licence": LICENCE["corpus"]}


def refusal(http, status, message):
    return JSONResponse(status_code=http, content={"status": status, "fallback": True,
                                                   "error": {"code": status, "message": message}})


def create_live_app(service=None, start=True):
    service = service or LiveService()
    app = FastAPI(title="Crosshold live API", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)
    extra = [o.strip().rstrip("/") for o in os.getenv("CROSSHOLD_ORIGINS", "").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=ORIGINS + extra, allow_origin_regex=ORIGIN_REGEX,
                       allow_methods=["GET", "POST"], allow_headers=["content-type"])
    app.state.service = service
    origin_host = service.env.get("CROSSHOLD_ORIGIN_HOST")
    if origin_host:
        @app.middleware("http")
        async def require_tunnel(request: Request, call_next):
            hosts = request.headers.getlist("host")
            if (not request.client or request.client.host != "127.0.0.1" or len(hosts) != 1
                    or not secrets.compare_digest(hosts[0].encode(), origin_host.encode())):
                return refusal(403, "forbidden", "invalid origin")
            return await call_next(request)


    if start:
        threading.Thread(target=service.load, name="live-warmup", daemon=True).start()

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        log.error("unhandled %s", type(exc).__name__)
        return refusal(500, "error", "the server could not answer; showing saved answers instead")

    @app.get("/health")
    def health():
        return service.health()

    @app.post("/ask")
    async def ask(request: Request):
        if not service.ready:
            return refusal(503, "warming" if not service.problem else "error",
                           "the live engine is starting" if not service.problem else "the live engine is unavailable")
        try:
            body = await request.json()
        except ValueError:
            return refusal(422, "invalid", "send JSON: {\"question\": \"...\"}")
        question = body.get("question") if isinstance(body, dict) else None
        if not isinstance(question, str) or not question.strip():
            return refusal(422, "invalid", "question: a non-empty string is required")
        question = question.strip()
        if len(question) > MAX_QUESTION_CHARS:
            return refusal(422, "invalid", f"question: at most {MAX_QUESTION_CHARS} characters")
        limited = service.limiter.check(service.client_key(request))
        if limited:
            return refusal(429, "rate_limited", limited)
        if service.ledger.remaining() < service.worst_case():
            return refusal(503, "capped", "today's live budget is used up; showing saved answers instead")
        if service.in_flight >= service.slots:
            return refusal(429, "busy", "the live engine is busy; try again in a minute")
        cancelled = threading.Event()
        deadline = time.monotonic() + service.timeout
        worker = asyncio.create_task(asyncio.to_thread(service._retrieve, question, deadline, cancelled))
        service.in_flight += 1

        def release(done):
            service.in_flight -= 1
            if not done.cancelled():
                done.exception()  # consume late failures after a timeout

        try:
            record = await asyncio.wait_for(service.answer(question, worker), service.timeout)
            log.info("answered: %d ms, $%.4f", record["latency_ms"], record["cost_usd"])
            return service.public(record, question)
        except BudgetExceeded:
            return refusal(503, "capped", "today's live budget is used up; showing saved answers instead")
        except asyncio.TimeoutError:
            return refusal(504, "timeout", "the answer took too long; showing saved answers instead")
        except Exception as e:  # model or retrieval error: the type only, never its text
            log.error("ask failed: %s", type(e).__name__)
            return refusal(502, "error", "the live engine could not answer; showing saved answers instead")
        finally:
            cancelled.set()
            if worker.done():
                release(worker)
            else:
                worker.add_done_callback(release)

    return app
