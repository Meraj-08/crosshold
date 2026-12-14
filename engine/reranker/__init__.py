"""Cross-encoder reranker for the vector_filtered arm.

    rerank(query: str, texts: list[str]) -> list[float]     one relevance score per text, higher is better

RERANK_MODEL through fastembed (ONNX, local, no API call, no spend). Inputs longer than the model's
512-token window are truncated by the model's tokenizer, so callers pass one ~400-token chunk per
candidate (engine/vector chunks), not whole passages.
"""
from __future__ import annotations

import os
import threading

from engine.vector.index import model_cache_dir

RERANK_MODEL = os.environ.get("CROSSHOLD_RERANK_MODEL", "BAAI/bge-reranker-base")

_lock = threading.Lock()
_models: dict[str, object] = {}


def _model(name: str):
    with _lock:
        if name not in _models:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            _models[name] = TextCrossEncoder(name, cache_dir=model_cache_dir())
        return _models[name]


def rerank(query: str, texts: list[str], model: str = RERANK_MODEL) -> list[float]:
    if not texts:
        return []
    encoder = _model(model)
    with _lock:
        return [float(s) for s in encoder.rerank(query, texts, batch_size=16)]
