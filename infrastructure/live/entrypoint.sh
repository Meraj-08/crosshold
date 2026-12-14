#!/bin/sh
# Start the live API (backend/live.py). The data is never in the image: it is either mounted at $CROSSHOLD_DATA
# (default /data) or, when CROSSHOLD_DATA_REPO is set, downloaded there at startup from that PRIVATE Hugging Face
# dataset with the HF_TOKEN secret. Expected layout under $CROSSHOLD_DATA:
#   data/finmultihopqa/corpus.jsonl            the corpus (CC BY-NC text: keep the dataset private)
#   vector/finmultihopqa/BAAI__bge-base-en-v1.5/ the vector index (v2)
#   fastembed.tar (or fastembed/)               the embedding and reranker model cache; a tar keeps its symlinks
#   graph/fmqa-sonnet55-full-70ce62d-a71e.kuzu the graph (namespace fmqa-sonnet55-full-70ce62d-a71e)
set -eu
DATA="${CROSSHOLD_DATA:-/data}"
if [ -n "${CROSSHOLD_DATA_REPO:-}" ]; then
  python /app/infrastructure/live/fetch_data.py "$CROSSHOLD_DATA_REPO" "$DATA"
fi
for need in data/finmultihopqa/corpus.jsonl vector/finmultihopqa "graph/${CROSSHOLD_GRAPH:-fmqa-sonnet55-full-70ce62d-a71e.kuzu}"; do
  [ -e "$DATA/$need" ] || { echo "missing $DATA/$need" >&2; exit 1; }
done
# The engine reads the corpus, index and model cache under the code root; point those paths at the data.
mkdir -p /app/.cache
ln -sfn "$DATA/data" /app/data
ln -sfn "$DATA/vector" /app/.cache/vector
if [ -f "$DATA/fastembed.tar" ]; then
  mkdir -p "$CROSSHOLD_STATE/fastembed" && tar -xf "$DATA/fastembed.tar" -C "$CROSSHOLD_STATE/fastembed"
  ln -sfn "$CROSSHOLD_STATE/fastembed" /app/.cache/fastembed
elif [ -d "$DATA/fastembed" ]; then
  ln -sfn "$DATA/fastembed" /app/.cache/fastembed
else
  echo "missing $DATA/fastembed.tar" >&2; exit 1
fi
# The graph is opened by one process; give it a private writable copy so the mounted original is never modified.
mkdir -p "$CROSSHOLD_STATE/graph"
cp "$DATA/graph/${CROSSHOLD_GRAPH:-fmqa-sonnet55-full-70ce62d-a71e.kuzu}" "$CROSSHOLD_STATE/graph/"
export CROSSHOLD_STORE="kuzu:$CROSSHOLD_STATE/graph/${CROSSHOLD_GRAPH:-fmqa-sonnet55-full-70ce62d-a71e.kuzu}"
exec python -m uvicorn backend.app:app --host 0.0.0.0 --port "${PORT:-7860}" --workers 1 --no-server-header --no-proxy-headers
