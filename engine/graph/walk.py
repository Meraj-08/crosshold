"""Graph side of retrieval: from entry nodes to scored passages with the paths that support them.

Every read is a SelfGraph store call (`neighbors`, `relations.evidence`), so the same code walks
HydraDB or the embedded Kuzu store. Calls are made one at a time in sorted order, so a question
always gives the same result on the same graph.

Level 0, used by both hybrid arms (the extracted facts, no traversal):
  a. Passage -MENTIONS-> entry concept: weight = entry score / log2(2 + passages mentioning it).
  b. Relations between two entry nodes (e.g. Duke Energy -HOLDS_STAKE_IN-> Sabal Trail when both
     are named): each evidence passage gets 2 x the mean entry score.

The walk, `walk=True` only (hybrid; hybrid_no_walk sets it False and nothing else changes):
  c. From every entry node, follow concept relations (not spine, not MENTIONS) to nodes that are
     not entry nodes, up to `depth` hops. At each node the incident relations are ordered by
     relevance to the question (relation type named by an intent word, other end's name overlapping
     the question), then by id, and the best `per_node` are kept; the best `max_frontier` nodes are
     expanded at the next hop. Weight = gamma^hop * parent weight * (base + intent/2 + overlap):
     a node the question does not name counts little unless it bridges.
     A node reached from two or more entry nodes is a bridge: its relations count double.
  d. For the best `bridge_mentions` nodes reached, passages that mention them are added too
     (only from the anchor companies' filings when the question names companies).

Evidence: the best `max_relations` relations by weight get their evidence passages; a relation
with n evidence passages gives each weight / log2(1 + n). A passage's score is its strongest
credit plus `others` x the sum of its other credits, so many weak facts do not outrank one strong
one. Every credit is multiplied by the
metadata preference: x`other_company` when the question names companies and the passage is from
another company, x`other_year` when it names years and the passage's label is not targeted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from engine.extraction.prepare import passage_of
from engine.graph.entry import EntityCatalog, EntryNodes, content_tokens
from engine.ontology.schema import CONCEPT_RELATION_TYPES


@dataclass(frozen=True)
class WalkParams:
    walk: bool = True
    depth: int = 2
    gamma: float = 0.5
    max_frontier: int = 12
    per_node: int = 15
    expand_limit: int = 200
    mention_limit: int = 100
    evidence_limit: int = 20
    max_relations: int = 150
    bridge_mentions: int = 5
    max_candidates: int = 50
    other_company: float = 0.5
    other_year: float = 0.7
    base: float = 0.1
    others: float = 0.25

    def without_walk(self) -> "WalkParams":
        return replace(self, walk=False)


@dataclass(frozen=True)
class Hop:
    src: str
    relation: str
    dst: str
    passage_id: str | None

    def to_dict(self) -> dict:
        return {"from": self.src, "relation": self.relation, "to": self.dst, "passage_id": self.passage_id}


@dataclass
class Candidate:
    passage_id: str
    score: float = 0.0
    path: list[Hop] = field(default_factory=list)
    path_weight: float = -1.0
    total: float = 0.0
    # Entry entities whose credit reached this passage. Two or more make it a bridge passage. Recorded
    # for fusion (engine/hybrid/fusion.py); it does not enter the score.
    roots: set[str] = field(default_factory=set)


@dataclass
class _Job:
    relation: object  # selfgraph Relation
    weight: float
    chain: tuple  # relations walked before this one, entry first
    level: int  # 0 = between entry nodes, else walk hop
    roots: frozenset = frozenset()  # entry entities this relation was reached from


def _overlap(name: str, q_tokens: set[str], catalog: EntityCatalog) -> float:
    toks = content_tokens(name)
    total = sum(catalog.idf(t) for t in toks)
    return sum(catalog.idf(t) for t in toks if t in q_tokens) / total if total else 0.0


async def graph_candidates(
    graph, question: str, entries: EntryNodes, catalog: EntityCatalog, meta: dict, params: WalkParams
) -> list[Candidate]:
    """Scored passages, best first, at most params.max_candidates. meta: passage_id -> (ticker, label)."""
    q_tokens = set(content_tokens(question))
    names: dict[str, str] = {e.id: e.name for e in catalog.entities.values()}
    entry_ids = set(entries.ids)
    cands: dict[str, Candidate] = {}

    def prefer(pid: str) -> float:
        ticker, label = meta.get(pid, (None, None))
        m = 1.0
        if entries.anchor_tickers and ticker not in entries.anchor_tickers:
            m *= params.other_company
        if entries.year_labels and label not in entries.year_labels:
            m *= params.other_year
        return m

    def credit(pid: str, weight: float, path: list[Hop], roots=()) -> None:
        if pid not in meta:
            return
        w = weight * prefer(pid)
        c = cands.setdefault(pid, Candidate(pid))
        c.roots.update(roots)
        c.total += w
        # Keep the strongest single support as the passage's path; ties go to the shorter path.
        if w > c.path_weight or (w == c.path_weight and len(path) < len(c.path)):
            c.path, c.path_weight = path, w

    async def mentions(node: str):
        nb = await graph.neighbors(node, direction="in", types=["MENTIONS"], limit=params.mention_limit)
        return sorted(
            str(n.entity.properties.get("passage_id") or n.entity.name)
            for n in nb.neighbors
            if n.entity.type == "Passage"
        )

    # a. passages mentioning entry concepts
    for c in sorted(entries.concepts):
        pids = await mentions(c)
        w = entries.concepts[c] / math.log2(2 + len(pids))
        for pid in pids:
            credit(pid, w, [Hop(pid, "MENTIONS", names.get(c, c), pid)], (c,))

    # Incident concept relations of every entry node; shared by b and c.
    incident: dict[str, list] = {}
    for e in sorted(entry_ids):
        nb = await graph.neighbors(e, direction="both", types=list(CONCEPT_RELATION_TYPES), limit=params.expand_limit)
        for n in nb.neighbors:
            names.setdefault(n.entity.id, n.entity.name)
        incident[e] = sorted(nb.relations, key=lambda r: r.id)

    jobs: dict[str, _Job] = {}

    def add_job(rel, weight: float, chain: tuple, level: int, roots=()) -> None:
        old = jobs.get(rel.id)
        merged = frozenset(roots) | (old.roots if old else frozenset())
        if old is None or weight > old.weight:
            jobs[rel.id] = _Job(rel, weight, chain, level, merged)
        else:
            old.roots = merged

    # b. facts between two entry nodes
    for e in sorted(incident):
        for r in incident[e]:
            other = r.to_entity if r.from_entity == e else r.from_entity
            if other in entry_ids:
                add_job(r, 2.0 * (entries.weight(e) + entries.weight(other)) / 2, (), 0, (e, other))

    # c + d. the walk
    reached_weight: dict[str, float] = {}
    if params.walk:
        roots: dict[str, set[str]] = {}
        frontier = [(entries.weight(e), e, (), e) for e in sorted(entry_ids)]
        for hop in range(1, params.depth + 1):
            frontier.sort(key=lambda f: (-f[0], f[1]))
            nxt: dict[str, tuple] = {}
            for w_node, node, chain, root in frontier[: params.max_frontier]:
                if node in incident:
                    rels = incident[node]
                else:
                    nb = await graph.neighbors(
                        node, direction="both", types=list(CONCEPT_RELATION_TYPES), limit=params.expand_limit
                    )
                    for n in nb.neighbors:
                        names.setdefault(n.entity.id, n.entity.name)
                    rels = sorted(nb.relations, key=lambda r: r.id)
                seen = {node, *(x for r in chain for x in (r.from_entity, r.to_entity))}
                scored = []
                for r in rels:
                    other = r.to_entity if r.from_entity == node else r.from_entity
                    if other in entry_ids or other in seen:
                        continue
                    intent = 1.0 if r.type in entries.intents else 0.0
                    lex = _overlap(names.get(other, other), q_tokens, catalog)
                    scored.append((-(intent + lex), r.id, r, other, intent, lex))
                scored.sort(key=lambda s: (s[0], s[1]))
                for _, _, r, other, intent, lex in scored[: params.per_node]:
                    w = params.gamma**hop * w_node * (params.base + intent / 2 + lex)
                    add_job(r, w, chain, hop, (root,))
                    roots.setdefault(other, set()).add(root)
                    if other not in nxt or w > nxt[other][0]:
                        nxt[other] = (w, other, (*chain, r), root)
                    reached_weight[other] = max(reached_weight.get(other, 0.0), w)
            frontier = list(nxt.values())
        bridges = {n for n, rs in roots.items() if len(rs) >= 2}
        for j in jobs.values():
            if j.level and ({j.relation.from_entity, j.relation.to_entity} & bridges):
                j.weight *= 2.0
        for node in [n for _, n in sorted((-w, n) for n, w in reached_weight.items())][: params.bridge_mentions]:
            pids = await mentions(node)
            w = reached_weight[node] * params.gamma / math.log2(2 + len(pids))
            for pid in pids:
                if entries.anchor_tickers and meta.get(pid, (None,))[0] not in entries.anchor_tickers:
                    continue
                credit(pid, w, [Hop(pid, "MENTIONS", names.get(node, node), pid)], roots.get(node, ()))

    # Evidence passages of the best relations.
    evidence: dict[str, list[str]] = {}
    ordered = sorted(jobs.values(), key=lambda j: (-j.weight, j.relation.id))[: params.max_relations]
    for j in ordered:
        page = await graph.relations.evidence(j.relation.id, limit=params.evidence_limit)
        evidence[j.relation.id] = sorted({passage_of(ev.source_id) for ev in page.items if ev.source_id})

    def rep(rel) -> str | None:
        pids = [p for p in evidence.get(rel.id, []) if p in meta]
        return sorted(pids, key=lambda p: (-prefer(p), p))[0] if pids else None

    def hop_of(rel, pid) -> Hop:
        return Hop(names.get(rel.from_entity, rel.from_entity), rel.type, names.get(rel.to_entity, rel.to_entity), pid)

    for j in ordered:
        pids = evidence[j.relation.id]
        if not pids:
            continue
        share = j.weight / math.log2(1 + len(pids))
        prefix = [hop_of(r, rep(r)) for r in j.chain]
        for pid in pids:
            credit(pid, share, [*prefix, hop_of(j.relation, pid)], j.roots)

    for c in cands.values():
        c.score = round(c.path_weight + params.others * (c.total - c.path_weight), 9)
    ranked = sorted(cands.values(), key=lambda c: (-c.score, c.passage_id))
    return ranked[: params.max_candidates]
