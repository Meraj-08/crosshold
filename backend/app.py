"""Crosshold backend API. Run from the repository root: uv run python -m uvicorn backend.app:app --reload

Routes and example responses are in backend/README.md.
- /companies, /evidence, /benchmarks and /compare serve files on disk through backend/store.py.
- /ask, /graph and /history go through the Engine in backend/engine.py. By default that is the
  placeholder, whose data is marked "placeholder": true. CROSSHOLD_ENGINE=generation selects
  backend/generation_engine.py instead.
Every route takes the dataset explicitly. Nothing here reads the gold passages or reference answers.
"""
import datetime, inspect, os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from engine.generation.context import DEFAULT_CONTEXT_BUDGET

from .demo import DATASET, Demo, check_public
from .engine import PLACEHOLDER_NOTICE, PlaceholderEngine
from .store import ARM_NAME, DATASETS, ApiError, Store, filing_reference

ROOT = Path(__file__).resolve().parent.parent
ARMS = ("vector", "vector_filtered", "selfgraph_stock", "hybrid", "hybrid_no_walk")  # contracts/README.md section 5
TOP_K, TOKEN_BUDGET = 10, DEFAULT_CONTEXT_BUDGET


class AskRequest(BaseModel):
    dataset: str
    question: str = Field(min_length=1)
    arm: str = "hybrid"
    top_k: int = Field(TOP_K, ge=1, le=50)
    token_budget: int = Field(TOKEN_BUDGET, ge=1)
    question_id: Optional[str] = None


def create_app(root=None, engine=None):
    """root: the directory holding datasets/, data/ and results/ (default: the repository, or $CROSSHOLD_ROOT).
    engine: an Engine from backend/engine.py (default: what $CROSSHOLD_ENGINE selects, else the placeholder)."""
    demo = os.getenv("CROSSHOLD_DEMO") == "1"
    if demo:
        store = engine = Demo()
    else:
        store = Store(root or os.environ.get("CROSSHOLD_ROOT") or ROOT)
    if engine is None and (os.environ.get("CROSSHOLD_ENGINE") or "placeholder") != "placeholder":
        from .generation_engine import from_environment  # imported only when asked for: it loads the model client
        engine = from_environment(store)
    engine = engine or PlaceholderEngine(store)
    app = FastAPI(title="Crosshold API", version="0.1.0")
    app.add_middleware(CORSMiddleware, allow_origins=[
        origin.strip().rstrip("/") for origin in os.getenv("CROSSHOLD_ORIGINS", "").split(",") if origin.strip()
    ], allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
                       allow_methods=["GET", "POST"], allow_headers=["*"])

    def error(status, code, message):
        return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        problems = "; ".join(f"{'.'.join(str(part) for part in e['loc'][1:]) or 'body'}: {e['msg']}" for e in exc.errors())
        return error(422, "invalid_request", problems)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(exc.status_code, "not_found" if exc.status_code == 404 else "http_error", str(exc.detail))

    def reply(dataset, placeholder=False, **payload):
        """Every response names its dataset and says whether it is placeholder data."""
        result = {"dataset": dataset, "placeholder": placeholder, **({"notice": PLACEHOLDER_NOTICE} if placeholder else {}),
                **payload}

        if demo:
            check_public(result)
        return result

    # ---- served from files ----

    @app.get("/health")
    def health():
        datasets = {}
        for dataset in ((DATASET,) if demo else DATASETS):
            corpus = store.corpus(dataset)
            questions = store.questions(dataset)
            datasets[dataset] = {"corpus_passages": None if corpus is None else len(corpus),
                                 "questions": None if questions is None else len(questions),
                                 "benchmarks": len(store.benchmarks(dataset)), "arms_with_answers": store.arms(dataset)}
        return {"status": "ok", "engine": engine.describe(), "datasets": datasets}

    @app.get("/companies")
    def companies(dataset: str = Query(...)):
        store.check_dataset(dataset)
        return reply(dataset, **store.companies(dataset))

    @app.get("/evidence")
    def evidence(dataset: str = Query(...), passage_id: str = Query(..., min_length=1)):
        store.check_dataset(dataset)
        passage = store.passage(dataset, passage_id)
        return reply(dataset, passage=passage, filing_reference=filing_reference(passage))

    def has_standin(arms):
        return any(name == "standin" or name.startswith("standin_") for name in arms)

    def offline_result(result):
        return has_standin(result["arms"]) or result.get("judge", {}).get("model") == "offline"

    def saved_reply(dataset, offline, **payload):
        if offline:
            return reply(dataset, True, notice="Includes offline stand-in output for pipeline testing.", **payload)
        return reply(dataset, **payload)

    @app.get("/benchmarks")
    def benchmarks(dataset: str = Query(...), name: Optional[str] = Query(None)):
        if not (demo and dataset == "finrate"):
            store.check_dataset(dataset)
        saved = store.benchmarks(dataset)
        if name is not None:
            if name not in saved:
                raise ApiError(404, "unknown_benchmark", f"no saved result {name!r} for {dataset}")
            return saved_reply(dataset, offline_result(saved[name]), name=name, result=saved[name])
        keys = ("split", "population", "questions", "k", "retrieval_only", "judge")
        return saved_reply(dataset, any(map(offline_result, saved.values())), benchmarks=[
            {"name": stem, **{k: result[k] for k in keys if k in result},
             "arms": {arm: {k: summary.get(k) for k in ("records", "missing", "complete", "overall", "build") if k in summary}
                      for arm, summary in result["arms"].items()}}
            for stem, result in saved.items()])

    @app.get("/compare")
    def compare(dataset: str = Query(...), question_id: str = Query(..., min_length=1),
                arm: Optional[list[str]] = Query(None)):
        store.check_dataset(dataset)
        for name in arm or []:
            if not ARM_NAME.fullmatch(name):
                raise ApiError(422, "invalid_request", f"arm: {name!r} is not an arm name")
        arms = list(dict.fromkeys(arm)) if arm else store.arms(dataset)
        records = {name: store.answers(dataset, name).get(question_id) for name in arms}
        if not any(records.values()):
            raise ApiError(404, "unknown_question", f"no saved answer for question {question_id!r} in {dataset}"
                           + (f" from {', '.join(arms)}" if arms else ""))
        questions = store.questions(dataset)  # proposed shared file; the key is left out until it exists
        text = {} if questions is None else {"question": questions.get(question_id)}
        answered = [name for name, row in records.items() if row]
        return saved_reply(dataset, has_standin(answered), question_id=question_id, **text,
                           answers=[records[name] for name in answered],
                           missing_arms=[name for name, r in records.items() if not r])

    @app.get("/questions")
    def questions(dataset: str = Query(...), q: Optional[str] = Query(None), answered: bool = Query(False),
                  limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        """Question ids and text from the questions file, with the arms that have a saved answer for each.
        q filters by case-insensitive substring of the id or the text; answered=true keeps answered questions only."""
        store.check_dataset(dataset)
        texts = store.questions(dataset)
        arms = store.arms(dataset)
        answered_by = {name: store.answers(dataset, name) for name in arms}
        ids = list(texts) if texts is not None else []
        ids += sorted({qid for records in answered_by.values() for qid in records} - set(ids))
        rows = [{"question_id": qid, "question": (texts or {}).get(qid),
                 "arms": [name for name in arms if qid in answered_by[name]]} for qid in ids]
        if q:
            needle = q.lower()
            rows = [r for r in rows if needle in r["question_id"].lower() or needle in (r["question"] or "").lower()]
        if answered:
            rows = [r for r in rows if r["arms"]]
        return saved_reply(dataset, has_standin(arms), questions_file=texts is not None, total=len(rows),
                           offset=offset, questions=rows[offset:offset + limit], arms=arms)

    # ---- served by the engine ----

    @app.post("/ask")
    async def ask(body: AskRequest):
        store.check_dataset(body.dataset)
        if not demo and body.arm not in ARMS:
            raise ApiError(422, "invalid_request", f"arm: {body.arm!r} is not one of {', '.join(ARMS)}")
        answer = engine.ask(body.dataset, body.question, body.arm, body.top_k, body.token_budget, body.question_id)
        if inspect.isawaitable(answer):
            answer = await answer
        return reply(body.dataset, engine.is_placeholder("ask"), request=body.model_dump(), answer=answer)

    @app.get("/graph")
    def graph(dataset: str = Query(...), question: str = Query(..., min_length=1),
              top_k: int = Query(TOP_K, ge=1, le=50), token_budget: int = Query(TOKEN_BUDGET, ge=1)):
        store.check_dataset(dataset)
        return reply(dataset, engine.is_placeholder("graph"), question=question,
                     retrieval=engine.graph(dataset, question, top_k, token_budget))

    @app.get("/history")
    def history(dataset: str = Query(...), company: str = Query(..., min_length=1),
                topic: Optional[str] = Query(None), as_of: Optional[str] = Query(None)):
        store.check_dataset(dataset)
        if company not in {c["company"] for c in store.companies(dataset)["companies"]}:
            raise ApiError(404, "unknown_company", f"no company {company!r} in {dataset}")
        if as_of is not None:
            try:
                as_of = datetime.date.fromisoformat(as_of).isoformat()
            except ValueError:
                raise ApiError(422, "invalid_request", f"as_of: {as_of!r} is not a date in the form YYYY-MM-DD")
        return reply(dataset, engine.is_placeholder("history"), company=company, topic=topic, as_of=as_of,
                     periods=engine.history(dataset, company, topic, as_of))

    return app


def _make_app():
    """CROSSHOLD_MODE=live: the public live service in backend/live.py (/health and /ask only). Otherwise create_app()."""
    if os.getenv("CROSSHOLD_MODE") == "live":
        from .live import create_live_app
        return create_live_app()
    return create_app()


app = _make_app()
