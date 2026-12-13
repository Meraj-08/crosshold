"""Export the question text of the frozen slice, and nothing else.

Usage: uv run python datasets/finmultihopqa/export_questions.py data/finmultihopqa/test.parquet
Input:  the FinMultiHopQA test split, and the frozen question ids (dev_ids.json and retrieval_ids.json).
Output: data/finmultihopqa/questions.jsonl, one {"question_id": ..., "question": ...} per line, sorted by id.

Only the `id` and `question` columns are read from the benchmark file. Reference answers, reasoning
steps, evidence, nodes and patterns are never loaded, so they cannot reach the output. The gold
passages are not opened and nothing under frozen/ is written.
"""
import hashlib, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def export(source, frozen=HERE / "frozen", out=ROOT / "data" / "finmultihopqa" / "questions.jsonl"):
    """Write the questions file and return how many questions it holds."""
    import pyarrow.parquet as pq
    source, frozen, out = Path(source), Path(frozen), Path(out)
    load = lambda name: json.loads((frozen / name).read_text())
    if hashlib.sha256(source.read_bytes()).hexdigest() != load("manifest.json")["source_sha256"]:
        sys.exit(f"{source} is not the file the slice was frozen from (checksum differs from manifest.json)")
    ids = sorted(set(load("dev_ids.json")) | set(load("retrieval_ids.json")))
    table = pq.read_table(source, columns=["id", "question"])
    text = dict(zip(table.column("id").to_pylist(), table.column("question").to_pylist()))
    missing = [q for q in ids if not isinstance(text.get(q), str) or not text[q].strip()]
    if missing:
        sys.exit(f"{len(missing)} frozen questions have no text in {source}, for example {missing[0]}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps({"question_id": q, "question": text[q]}, ensure_ascii=False) + "\n" for q in ids))
    return len(ids)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    target = ROOT / "data" / "finmultihopqa" / "questions.jsonl"
    print(f"wrote {export(sys.argv[1], out=target)} questions to {target.relative_to(ROOT)}")
