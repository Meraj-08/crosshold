"""SUPPLEMENTARY Fin-RATE. Rebuild the Fin-RATE paper's baseline retrievers (Jiang et al., KDD '26, arXiv 2602.07294,
Section 4.1.2 and Table 3) over our frozen corpus and questions, so they search the same haystack as our arms.

  BM25       Lucene/Elasticsearch BM25 (k1 1.2, b 0.75) over lowercased word tokens
  VM         sentence-transformers/all-MiniLM-L6-v2, cosine
  VF         FinLang/finance-embeddings-investopedia, cosine
  Hybrid     equal-weight fusion of min-max normalised BM25 and VF scores (the paper's main text; its appendix says
             MiniLM, the main text and Table 3 say finance embeddings)
  +R         BAAI/bge-reranker-v2-m3 over the first stage's top RERANK_DEPTH chunks

Every retriever ranks whole source chunks, as the paper does. The models truncate long chunks at their own maximum
lengths (256 tokens for MiniLM, 512 for the others); the paper gives no chunking or reranking depth. Only question
text goes in: gold is read afterwards, by the scorer. Rankings go to the ignored results/finrate/paper_baselines/.

  uv run --with sentence-transformers python evaluation/finrate/paper_baselines.py --split retrieval
"""
import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "hf"))
sys.path.insert(0, str(ROOT))
from evaluation.finrate.score import FROZEN, corpus_meta, population  # noqa: E402

OUT = ROOT / "results/finrate/paper_baselines"
DEPTH = 100          # first-stage candidates kept per question
RERANK_DEPTH = 20    # first-stage candidates the reranker sees
MODELS = {"VM": "sentence-transformers/all-MiniLM-L6-v2",
          "VF": "FinLang/finance-embeddings-investopedia"}
REVISIONS = {"sentence-transformers/all-MiniLM-L6-v2": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
             "FinLang/finance-embeddings-investopedia": "37d7594d02e3d656a241e099e39ac50ab921f999",
             "BAAI/bge-reranker-v2-m3": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"}
RERANKER = "BAAI/bge-reranker-v2-m3"
RETRIEVERS = ["BM25", "BM25+R", "VM", "VM+R", "VF", "VF+R", "Hybrid", "Hybrid+R"]


def tokens(text):
    return re.findall(r"\w+", text.lower())


class BM25:
    def __init__(self, docs, k1=1.2, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / len(self.len)
        df = Counter(w for t in self.tf for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}

    def scores(self, query):
        q = set(tokens(query))
        out = []
        for tf, length in zip(self.tf, self.len):
            norm = self.k1 * (1 - self.b + self.b * length / self.avg)
            out.append(sum(self.idf[w] * tf[w] * (self.k1 + 1) / (tf[w] + norm) for w in q if w in tf))
        return out


def top(scores, ids, n=DEPTH):
    order = sorted(range(len(ids)), key=lambda i: (-scores[i], ids[i]))[:n]
    return [(ids[i], float(scores[i])) for i in order]


def minmax(ranked):
    if not ranked:
        return {}
    hi, lo = ranked[0][1], ranked[-1][1]
    return {p: (s - lo) / (hi - lo) if hi > lo else 1.0 for p, s in ranked}


def device():
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


def dense(model_name, texts, queries):
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(model_name, device=device(), revision=REVISIONS[model_name])
    print(f"{model_name}: max_seq_length {model.max_seq_length}", file=sys.stderr)
    docs = model.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=True)
    qs = model.encode(queries, batch_size=64, normalize_embeddings=True, show_progress_bar=True)
    return qs @ docs.T


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="retrieval", choices=["dev", "retrieval"])
    args = ap.parse_args()
    if corpus_meta() is None:
        raise SystemExit("build the corpus first: make freeze DATASET=finrate")
    corpus = [json.loads(line) for line in (ROOT / "data/finrate/corpus.jsonl").open(encoding="utf-8")]
    ids = [row["passage_id"] for row in corpus]
    texts = [row["text"] for row in corpus]
    by_id = dict(zip(ids, texts))
    wanted, _, _ = population(args.split)
    questions = {}
    for line in (ROOT / "data/finrate/questions.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        if row["question_id"] in wanted:
            questions[row["question_id"]] = row["question"]
    qids = [q for q in wanted if q in questions]
    if len(qids) != len(wanted):
        raise SystemExit("questions.jsonl is missing questions of this split")
    queries = [questions[q] for q in qids]

    first = {}
    bm25 = BM25(texts)
    first["BM25"] = [top(bm25.scores(q), ids) for q in queries]
    for name, model in MODELS.items():
        sims = dense(model, texts, queries)
        first[name] = [top(list(row), ids) for row in sims]
    first["Hybrid"] = []
    for b, v in zip(first["BM25"], first["VF"]):
        nb, nv = minmax(b), minmax(v)
        fused = {p: 0.5 * nb.get(p, 0.0) + 0.5 * nv.get(p, 0.0) for p in set(nb) | set(nv)}
        first["Hybrid"].append(sorted(fused.items(), key=lambda x: (-x[1], x[0]))[:DEPTH])

    from sentence_transformers import CrossEncoder
    reranker = CrossEncoder(RERANKER, device=device(), max_length=512, revision=REVISIONS[RERANKER])
    pairs = sorted({(i, p) for name in ("BM25", "VM", "VF", "Hybrid") for i, ranked in enumerate(first[name])
                    for p, _ in ranked[:RERANK_DEPTH]})
    print(f"reranking {len(pairs)} unique pairs", file=sys.stderr)
    scores = reranker.predict([(queries[i], by_id[p]) for i, p in pairs], batch_size=16, show_progress_bar=True)
    cross = {pair: float(s) for pair, s in zip(pairs, scores)}

    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"split": args.split, "depth": DEPTH, "rerank_depth": RERANK_DEPTH, "models": MODELS,
            "reranker": RERANKER, "revisions": REVISIONS, "questions": len(qids)}
    for name in ("BM25", "VM", "VF", "Hybrid"):
        reranked = [sorted(((p, cross[(i, p)]) for p, _ in ranked[:RERANK_DEPTH]), key=lambda x: (-x[1], x[0]))
                    for i, ranked in enumerate(first[name])]
        for label, rows in ((name, first[name]), (name + "+R", reranked)):
            path = OUT / args.split / f"{label}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as out:
                for q, ranked in zip(qids, rows):
                    out.write(json.dumps({"question_id": q, "passage_ids": [p for p, _ in ranked]}) + "\n")
    (OUT / args.split / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"wrote {len(RETRIEVERS)} rankings to {OUT / args.split}", file=sys.stderr)


if __name__ == "__main__":
    main()
