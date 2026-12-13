"""The engine behind /ask and /graph once there is something to retrieve with: a retrieve function plus
answer generation (engine/generation). Not the default: the service uses it only when configured.

Environment, read by from_environment():
  CROSSHOLD_ENGINE=generation       select this engine (unset or "placeholder": the placeholder)
  CROSSHOLD_RETRIEVE=module:function  the retrieve function (default: the stand-in in engine/generation)
  CROSSHOLD_MODEL=<model id>        the answer model (default: "stand-in", which asks no model)
  CROSSHOLD_ALLOW_API_CALLS=1       permit paid calls to that model; needs CROSSHOLD_MAX_USD
  CROSSHOLD_MAX_USD=<dollars>       hard cap on what this server process may spend
Without CROSSHOLD_ALLOW_API_CALLS a real model is served from saved replies only, and a question with
no saved reply gets a 503.

/history has no real implementation yet, so this engine serves the placeholder's and marks it so.
A response that involved a stand-in retrieve function or the stand-in model is marked placeholder too.
"""
import asyncio, os

from engine.generation.generate import (STAND_IN_ARM, STAND_IN_MODEL, Budget, BudgetExceeded, Generator, NotCached,
                                        api_client, replay_client, stand_in_client)
from engine.generation.run import STAND_IN_RETRIEVE, Refused, load_retrieve

from .engine import Engine, PlaceholderEngine
from .store import ApiError


class GenerationEngine(Engine):
    name = "generation"

    def __init__(self, store, retrieve, client_for, *, model, budget=None, mode="stand-in", retrieve_name=None):
        """client_for(dataset) returns an llm.py-style client for that dataset's reply cache."""
        self.store, self.retrieve, self.client_for, self.model, self.budget = store, retrieve, client_for, model, budget
        self.mode, self.retrieve_name = mode, retrieve_name or getattr(retrieve, "__name__", "retrieve")
        self.placeholder = model == STAND_IN_MODEL or bool(getattr(retrieve, "stand_in", False))
        self._clients, self._history = {}, PlaceholderEngine(store)

    def is_placeholder(self, route):
        return route == "history" or self.placeholder

    def describe(self):
        return {**super().describe(), "model": self.model, "retrieve": self.retrieve_name, "mode": self.mode,
                "placeholder_routes": ["ask", "graph", "history"] if self.placeholder else ["history"]}

    def graph(self, dataset, question, top_k, token_budget):
        if getattr(self.retrieve, "dataset", dataset) != dataset:
            raise ApiError(422, "invalid_request", "retriever is bound to another dataset")
        return self.retrieve(question, dataset, top_k, token_budget)

    async def ask(self, dataset, question, arm, top_k, token_budget, question_id=None):
        corpus = self.store.require_corpus(dataset)
        retrieval = await asyncio.to_thread(self.graph, dataset, question, top_k, token_budget)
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
    if model == STAND_IN_MODEL:
        mode, client_for = "stand-in", lambda dataset: stand_in_client(cache / dataset)
    elif env.get("CROSSHOLD_ALLOW_API_CALLS") == "1":
        try:
            budget = Budget(float(env["CROSSHOLD_MAX_USD"]))
        except (KeyError, ValueError):
            raise ValueError("CROSSHOLD_ALLOW_API_CALLS=1 needs CROSSHOLD_MAX_USD, the most this server may spend")
        if budget.max_usd <= 0:
            raise ValueError("CROSSHOLD_MAX_USD must be more than zero")
        mode, client_for = "api", lambda dataset: api_client(model, cache / dataset)
    else:
        mode, client_for = "replay", lambda dataset: replay_client(model, cache / dataset)
    return GenerationEngine(store, retrieve, client_for, model=model, budget=budget, mode=mode, retrieve_name=spec)
