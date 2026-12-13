#!/bin/sh
# Start, stop or wipe a local HydraDB node for one dataset.
#   infrastructure/hydradb.sh up|down|wipe|status [finmultihopqa|finrate]
# Each dataset gets its own container, data directory and ports, so the two
# benchmarks never share a graph. Loopback only; development token, not a secret.
set -eu
cmd="${1:-status}"; dataset="${2:-finmultihopqa}"
case "$dataset" in
  finmultihopqa) bolt=7687; https=8443; health=9090 ;;
  finrate)       bolt=7688; https=8444; health=9091 ;;
  *) echo "unknown dataset: $dataset" >&2; exit 2 ;;
esac
image="ghcr.io/hydra-db/hydradb:0.5.0"
name="hydradb-$dataset"
root="$(cd "$(dirname "$0")/.." && pwd)/.hydradb/$dataset"

case "$cmd" in
  up)
    mkdir -p "$root/store"
    [ -f "$root/auth-token" ] || { printf '%s\n' 'local-development-token-32-bytes' > "$root/auth-token"; chmod 600 "$root/auth-token"; }
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" \
      -p "127.0.0.1:$bolt:7687" -p "127.0.0.1:$https:8443" -p "127.0.0.1:$health:9090" \
      -v "$root/store:/data" -v "$root/auth-token:/run/secrets/auth-token:ro" \
      -e CLOUD_PROVIDER=local -e LOCAL_PATH=/data \
      -e GRAPH_NAMESPACE=default -e GRAPH_ID=default \
      -e GRAPH_CELL_ID=cell-0 -e GRAPH_CELLS=cell-0 -e GRAPH_NODE_ID=node-0 \
      -e "GRAPH_ADVERTISED_BOLT_ADDR=127.0.0.1:$bolt" \
      -e "GRAPH_BOLT_NODE_ADDRESSES=node-0=127.0.0.1:$bolt" \
      -e GRAPH_AUTH_TOKEN_FILE=/run/secrets/auth-token -e GRAPH_ALLOW_PLAINTEXT=true \
      "$image" >/dev/null
    for i in $(seq 1 60); do
      curl -fsS "http://127.0.0.1:$health/readyz" >/dev/null 2>&1 && { echo "$name READY bolt://127.0.0.1:$bolt"; exit 0; }
      sleep 1
    done
    echo "$name did not become ready" >&2; docker logs --tail 30 "$name" >&2; exit 1 ;;
  down)   docker rm -f "$name" >/dev/null 2>&1 || true; echo "$name stopped" ;;
  wipe)   docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$root/store"; echo "$name data removed" ;;
  status) curl -fsS "http://127.0.0.1:$health/readyz" >/dev/null 2>&1 && echo "$name READY" || echo "$name not running" ;;
  *) echo "usage: $0 up|down|wipe|status [dataset]" >&2; exit 2 ;;
esac
