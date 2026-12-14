"""The engine behind /ask and /graph once there is something to retrieve with: a retrieve function plus
answer generation (engine/generation). Not the default: the service uses it only when configured.

Environment, read by from_environment():
  CROSSHOLD_ENGINE=generation       select this engine (unset or "placeholder": the placeholder)
  CROSSHOLD_RETRIEVE=module:function  the retrieve function (default: the stand-in in engine/generation)
  CROSSHOLD_MODEL=<model id>        the answer model (default: "stand-in", which asks no model)
  CROSSHOLD_ALLOW_API_CALLS=1       permit paid calls to that model; needs CROSSHOLD_MAX_USD
  CROSSHOLD_ANSWER_TRANSPORT=claude-code  reach that model through `claude -p` on the signed-in subscription instead of
                                    the API (default "api"); without CROSSHOLD_ALLOW_API_CALLS, replay its saved replies.
                                    CROSSHOLD_MAX_USD then caps list-price-equivalent tokens. /health shows the transport
  CROSSHOLD_MAX_USD=<dollars>       hard cap on what this server process may spend
  CROSSHOLD_ARMS=contract           route /ask by its `arm`: the five contract arms, each with its own retrieve
                                    function (vector arms from engine.hybrid.vector_arms, graph arms from
                                    engine.hybrid.arms on CROSSHOLD_STORE). Unset: every arm uses CROSSHOLD_RETRIEVE
  CROSSHOLD_HISTORY=vector          serve /history from the vector index (engine/vector/history.py): each filing's
                                    passages ranked for the topic, with a verbatim best-matching sentence. No model call
Without CROSSHOLD_ALLOW_API_CALLS a real model is served from saved replies only, and a question with
no saved reply gets a 503.

/history is the placeholder's, marked so, unless CROSSHOLD_HISTORY=vector. Whether /history is placeholder does not
depend on the answer model: it asks none.
A response that involved a stand-in retrieve function or the stand-in model is marked placeholder too.
"""
import asyncio, os

from engine.generation.generate import (STAND_IN_ARM, STAND_IN_MODEL, STAND_IN_TRANSPORT, Budget, BudgetExceeded, Generator,
                                        NotCached, answer_transport, api_client, claude_code_client, replay_client, stand_in_client)
from engine.generation.run import STAND_IN_RETRIEVE, Refused, load_retrieve

from .engine import Engine, PlaceholderEngine
from .store import ApiError


CONTRACT_ARMS = {"vector": "engine.hybrid.vector_arms:vector", "vector_filtered": "engine.hybrid.vector_arms:vector_filtered",
                 "selfgraph_stock": "engine.hybrid.arms:selfgraph_stock", "hybrid": "engine.hybrid.arms:hybrid",
                 "hybrid_no_walk": "engine.hybrid.arms:hybrid_no_walk"}


class GenerationEngine(Engine):
    name = "generation"

    def __init__(self, store, retrieve, client_for, *, model, budget=None, mode="stand-in", retrieve_name=None, history=None,
                 retrievers=None, transport=None):
        """client_for(dataset) returns an llm.py-style client for that dataset's reply cache."""
        self.store, self.retrieve, self.client_for, self.model, self.budget = store, retrieve, client_for, model, budget
        self.mode, self.retrieve_name = mode, retrieve_name or getattr(retrieve, "__name__", "retrieve")
        self.placeholder = model == STAND_IN_MODEL or bool(getattr(retrieve, "stand_in", False))
        self._clients, self._history, self._real_history = {}, PlaceholderEngine(store), history
        self.retrievers = dict(retrievers or {})  # arm -> retrieve function; arms not here use `retrieve`
        self.transport = transport or (STAND_IN_TRANSPORT if model == STAND_IN_MODEL else "api")

    def is_placeholder(self, route):
        if route == "history":
            return self._real_history is None
        return self.placeholder

    def describe(self):
        return {**super().describe(), "model": self.model, "retrieve": self.retrieve_name, "mode": self.mode,
                "transport": self.transport, "arms": sorted(self.retrievers),
                "placeholder_routes": [r for r in ("ask", "graph", "history") if self.is_placeholder(r)]}

    def graph(self, dataset, question, top_k, token_budget, arm=None):
        retrieve = self.retrievers.get(arm, self.retrieve)
        if getattr(retrieve, "dataset", dataset) != dataset:
            raise ApiError(422, "invalid_request", "retriever is bound to another dataset")
        return retrieve(question, dataset, top_k, token_budget)

    async def ask(self, dataset, question, arm, top_k, token_budget, question_id=None):
        corpus = self.store.require_corpus(dataset)
        retrieval = await asyncio.to_thread(self.graph, dataset, question, top_k, token_budget, arm)
        if dataset not in self._clients:
            self._clients[dataset] = self.client_for(dataset)
        generator = Generator(self._clients[dataset], corpus, context_budget=token_budget, budget=self.budget)
        try:
            if self.placeholder:
                bound = getattr(self.retrieve, "arm", "")
                arm = bound if bound.startswith(STAND_IN_ARM + "_") else STAND_IN_ARM
            return await generator.answer(question, retrieval, arm,
                                          dataset=dataset, question_id=question_id)
        except NotCached:
            raise ApiError(503, "model_unavailable", "there is no saved reply for this question and this server may not call the model")
        except BudgetExceeded as e:
            raise ApiError(503, "spending_cap_reached", f"this server's spending cap is reached ({e})")
        except KeyError as e:
            raise ApiError(502, "retrieval_error", f"the retrieve function returned a passage outside the corpus: {e.args[0]}")
        except ApiError:
            raise
        except Exception as e:  # declined, cut off, or an API error
            raise ApiError(502, "model_error", f"{type(e).__name__}: {e}")

    def history(self, dataset, company, topic, as_of):
        if self._real_history is not None:
            return self._real_history(dataset, company, topic, as_of, self.store.corpus(dataset))
        return self._history.history(dataset, company, topic, as_of)


def from_environment(store, env=None):
    """The engine the environment asks for. Raises ValueError on a configuration that cannot be served."""
    env = os.environ if env is None else env
    kind = env.get("CROSSHOLD_ENGINE") or "placeholder"
    if kind == "placeholder":
        return PlaceholderEngine(store)
    if kind != "generation":
        raise ValueError(f"CROSSHOLD_ENGINE={kind!r}: use 'placeholder' or 'generation'")
    spec, model = env.get("CROSSHOLD_RETRIEVE") or STAND_IN_RETRIEVE, env.get("CROSSHOLD_MODEL") or STAND_IN_MODEL
    try:
        retrieve = load_retrieve(spec)
    except Refused as e:
        raise ValueError(f"CROSSHOLD_RETRIEVE: {e}")
    cache, budget = store.root / ".cache" / "generation", None
    try:
        transport = STAND_IN_TRANSPORT if model == STAND_IN_MODEL else answer_transport(env=env)
    except ValueError as e:
        raise ValueError(f"CROSSHOLD_ANSWER_TRANSPORT: {e}")
    if model == STAND_IN_MODEL:
        mode, client_for = "stand-in", lambda dataset: stand_in_client(cache / dataset)
    elif env.get("CROSSHOLD_ALLOW_API_CALLS") == "1":
        try:
            budget = Budget(float(env["CROSSHOLD_MAX_USD"]))
        except (KeyError, ValueError):
            raise ValueError("CROSSHOLD_ALLOW_API_CALLS=1 needs CROSSHOLD_MAX_USD, the most this server may spend")
        if budget.max_usd <= 0:
            raise ValueError("CROSSHOLD_MAX_USD must be more than zero")
        make = claude_code_client if transport == "claude-code" else api_client
        mode, client_for = "api", lambda dataset: make(model, cache / dataset)
    else:
        mode, client_for = "replay", lambda dataset: replay_client(model, cache / dataset, transport)
    retrievers = {}
    if env.get("CROSSHOLD_ARMS") == "contract":
        for name, arm_spec in CONTRACT_ARMS.items():
            try:
                retrievers[name] = load_retrieve(arm_spec)
            except Refused as e:
                raise ValueError(f"CROSSHOLD_ARMS: {name}: {e}")
    elif env.get("CROSSHOLD_ARMS") not in (None, ""):
        raise ValueError(f"CROSSHOLD_ARMS={env['CROSSHOLD_ARMS']!r}: use 'contract' or leave it unset")
    history = None
    if (env.get("CROSSHOLD_HISTORY") or "placeholder") == "vector":
        from engine.vector.history import history  # loads the vector index on first use
    elif env.get("CROSSHOLD_HISTORY") not in (None, "", "placeholder"):
        raise ValueError(f"CROSSHOLD_HISTORY={env['CROSSHOLD_HISTORY']!r}: use 'placeholder' or 'vector'")
    return GenerationEngine(store, retrieve, client_for, model=model, budget=budget, mode=mode, retrieve_name=spec,
                            history=history, retrievers=retrievers, transport=transport)
