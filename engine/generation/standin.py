"""A stand-in retrieve function, so the answer path can run before any real retriever exists.

It is not one of the benchmark's arms and its output is not a result. It ranks passages by how many
of the question's words they contain, which is enough to produce contract-shaped retrieval results
with real passage ids. The runner only accepts it under an arm name that starts with "standin".
"""
import json, os, re
from pathlib import Path

from .context import estimate_tokens

ROOT = Path(__file__).resolve().parent.parent.parent
WORD = re.compile(r"[a-z0-9]{4,}")
_corpora = {}


def _corpus(dataset):
    """[(passage_id, words, text)] for a dataset, read once from data/<dataset>/corpus.jsonl."""
    path = Path(os.environ.get("CROSSHOLD_ROOT") or ROOT) / "data" / dataset / "corpus.jsonl"
    if path not in _corpora:
        passages = (json.loads(line) for line in path.read_text().split("\n") if line.strip())  # newline only, as in run.py
        _corpora[path] = sorted((p["passage_id"], frozenset(WORD.findall(p["text"].lower())), p["text"]) for p in passages)
    return _corpora[path]


def retrieve(question, dataset, top_k, token_budget):
    """contracts/README.md section 3. Most shared words first; ties in passage id order."""
    asked = set(WORD.findall(question.lower()))
    ranked = sorted(_corpus(dataset), key=lambda p: (-len(asked & p[1]), p[0]))[:top_k]
    return {"passage_ids": [p[0] for p in ranked], "passages": [p[2] for p in ranked], "graph_paths": [],
            "retrieval_ms": 0, "tokens": sum(estimate_tokens(p[2]) for p in ranked)}


retrieve.stand_in = True
