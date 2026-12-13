# Local HydraDB

Run from the repository root with uv, Docker and a running Docker daemon.
On Apple Silicon Homebrew, add `/opt/homebrew/bin` to PATH if needed.
SelfGraph runs as a Python library in the uv environment.

```sh
make setup
infrastructure/hydradb.sh status finmultihopqa
infrastructure/hydradb.sh status finrate
uv run python infrastructure/check.py
```

`make setup` runs `uv sync`, then `infrastructure/hydradb.sh up` for
finmultihopqa and finrate in turn. Each up replaces the named container
and waits for HTTP /readyz. If another checkout already owns the nodes,
run only `uv sync`, the status commands and the check. Set HYDRADB_ROOT
to the absolute path of that checkout's .hydradb directory for the check.

| Dataset | Bolt | HTTPS | Health | Persistent directory |
| --- | ---: | ---: | ---: | --- |
| finmultihopqa | 7687 | 8443 | 9090 | .hydradb/finmultihopqa |
| finrate | 7688 | 8444 | 9091 | .hydradb/finrate |

The script binds HydraDB 0.5.0 to 127.0.0.1. Each dataset has its own
container, store/ directory and auth-token file. Both nodes use the
internal default graph. The script's down action preserves the store,
while wipe deletes the dataset's store.

The check uses SelfGraph's HydraDBStore over Bolt. It writes a temporary
Source in a unique namespace, reads it locally, checks that the identical
namespace and ID are absent on the other node, then deletes it and checks
removal. It repeats in reverse. No model credentials or calls are needed.

For a single ready node, use `uv run python infrastructure/check.py finmultihopqa`
or substitute `finrate`. This tests only that node's round trip.
