"""How hybrid combines its vector list with the graph's candidates. Pure functions over ranked ids.

Three modes, chosen by HybridConfig.fusion (default "rrf", the behaviour hybrid has always had):

rrf            Reciprocal rank fusion of the top graph_k graph candidates and the top vector_k vector
               passages: score(p) = sum over lists of 1 / (rrf_k + rank). Graph candidates the vector
               list lacks are inserted.

rescore        The vector list decides which passages compete; the graph only reorders them. A passage
               the graph also reaches moves up by at most `lift` positions:
                   position(p) = vector rank(p) - lift x strength(p)
               strength = its graph score / the best graph score for the question, in [0, 1], or 0 if
               the graph does not reach it. With support="bridge" only bridge passages (reached from
               two or more distinct entry entities) get a strength; the rest keep their vector rank.
               Ties go to the better vector rank. Nothing outside the vector list is ever added.

bridge-insert  rescore, then up to `insert_slots` bridge passages that are not already in the first
               top_k are inserted at position top_k - insert_slots, best graph score first. Only
               bridge passages are inserted, and only that many: everything else stays as rescore left it.

The vector list is whatever search hybrid is bound to (dense, filtered or BM25). Every mode returns
a ranked list; the shared budget rule (engine/hybrid/budget.py) then picks the passages shown.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

FUSION_MODES = ("rrf", "rescore", "bridge-insert")
SUPPORT = ("any", "bridge")


@dataclass(frozen=True)
class GraphSupport:
    """What fusion needs to know about one graph candidate."""
    passage_id: str
    score: float
    roots: int  # distinct entry entities that reached it

    @property
    def bridge(self) -> bool:
        return self.roots >= 2


def rrf(lists: Sequence[Sequence[str]], k: int) -> list[str]:
    score: dict[str, float] = {}
    for ranked in lists:
        for rank, pid in enumerate(ranked, start=1):
            score[pid] = score.get(pid, 0.0) + 1.0 / (k + rank)
    return sorted(score, key=lambda p: (-score[p], p))


def strengths(graph: Sequence[GraphSupport], support: str) -> dict[str, float]:
    """passage_id -> strength in [0, 1]: graph score over the best graph score of the question."""
    if support not in SUPPORT:
        raise ValueError(f"support must be one of {', '.join(SUPPORT)}")
    best = max((g.score for g in graph), default=0.0)
    if best <= 0:
        return {}
    return {g.passage_id: g.score / best for g in graph if g.score > 0 and (support == "any" or g.bridge)}


def rescore(vector: Sequence[str], graph: Sequence[GraphSupport], lift: float, support: str = "any") -> list[str]:
    """The vector list reordered by bounded graph support. Same members, never more."""
    if lift < 0:
        raise ValueError("lift cannot be negative")
    strength = strengths(graph, support)
    order = list(dict.fromkeys(vector))
    position = {p: rank - lift * strength.get(p, 0.0) for rank, p in enumerate(order, start=1)}
    rank = {p: r for r, p in enumerate(order, start=1)}
    return sorted(order, key=lambda p: (position[p], rank[p]))


def bridge_insert(vector: Sequence[str], graph: Sequence[GraphSupport], lift: float, support: str, top_k: int,
                  slots: int) -> list[str]:
    """rescore, plus at most `slots` bridge passages placed at position top_k - slots."""
    if slots < 0 or slots > top_k:
        raise ValueError("insert slots must be between 0 and top_k")
    ranked = rescore(vector, graph, lift, support)
    head = set(ranked[:top_k])
    inserts = [g.passage_id for g in sorted(graph, key=lambda g: (-g.score, g.passage_id))
               if g.bridge and g.passage_id not in head][:slots]
    if not inserts:
        return ranked
    rest = [p for p in ranked if p not in inserts]
    at = max(0, top_k - len(inserts))
    return rest[:at] + inserts + rest[at:]


def fuse(mode: str, vector: Sequence[str], graph: Sequence[GraphSupport], *, graph_k: int, rrf_k: int, lift: float,
         support: str, top_k: int, insert_slots: int) -> list[str]:
    """The ranked list hybrid hands to the budget rule, for one fusion mode."""
    if mode == "rrf":
        return rrf([[g.passage_id for g in graph[:graph_k]], list(vector)], rrf_k)
    if mode == "rescore":
        return rescore(vector, graph, lift, support)
    if mode == "bridge-insert":
        return bridge_insert(vector, graph, lift, support, top_k, insert_slots)
    raise ValueError(f"unknown fusion mode {mode!r}: {', '.join(FUSION_MODES)}")
