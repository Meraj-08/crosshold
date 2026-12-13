"""Open the dataset's graph: HydraDB for real runs, embedded Kuzu for dry runs and tests.

HydraDB: the node infrastructure/hydradb.sh starts for the dataset (own container, ports and
data directory), namespace = dataset name. Kuzu comes from the `kuzu` package
in the dev dependency group (`uv sync`).
"""
from __future__ import annotations

import re
import urllib.request
from pathlib import Path

from selfgraph import SelfGraph

from engine.ontology.schema import SCHEMA

ROOT = Path(__file__).resolve().parents[2]
# Ports from infrastructure/hydradb.sh.
HYDRADB_PORTS = {"finmultihopqa": (7687, 9090), "finrate": (7688, 9091)}


def hydradb_ready(dataset: str) -> bool:
    _, health = HYDRADB_PORTS[dataset]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{health}/readyz", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def open_store(kind: str, dataset: str):
    """kind: "hydradb", "memory" (Kuzu in memory), or "kuzu:<path>"."""
    if kind == "hydradb":
        from selfgraph import HydraDBStore

        if dataset not in HYDRADB_PORTS:
            raise ValueError(f"no HydraDB node for dataset {dataset!r}")
        if not hydradb_ready(dataset):
            raise RuntimeError(
                f"HydraDB for {dataset} is not running (infrastructure/hydradb.sh status {dataset}). "
                "Use --store memory for a dry run."
            )
        bolt, _ = HYDRADB_PORTS[dataset]
        # The local node's development token, written by hydradb.sh up; not a secret.
        token = (ROOT / ".hydradb" / dataset / "auth-token").read_text().strip()
        return HydraDBStore(f"bolt://127.0.0.1:{bolt}", auth=("neo4j", token))
    if kind == "memory" or kind.startswith("kuzu:"):
        try:
            from selfgraph import KuzuStore
            import kuzu  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("the Kuzu store needs the kuzu package: run `uv sync` (kuzu is in the dev group)") from exc
        if kind == "memory":
            return KuzuStore(":memory:")
        path = Path(kind.split(":", 1)[1])
        path.parent.mkdir(parents=True, exist_ok=True)
        return KuzuStore(str(path))
    raise ValueError(f"unknown store {kind!r}: use hydradb, memory or kuzu:<path>")


DRYRUN_PREFIX = "dryrun-"


def is_dryrun_namespace(namespace: str | None) -> bool:
    return re.fullmatch(rf"{DRYRUN_PREFIX}[a-z0-9-]+", namespace or "") is not None


def open_graph(kind: str, dataset: str, namespace: str | None = None) -> SelfGraph:
    """SelfGraph over the dataset's namespace (or a throwaway `dryrun-*` one) with the Crosshold schema.

    No LLM is configured on the graph: extraction runs in engine/extraction/extractor.py and the
    facts are written with insert.text(..., facts=...). contradiction="off" because values are not
    stored on relations, so nothing should ever be retired.
    """
    return SelfGraph(
        store=open_store(kind, dataset),
        namespace=namespace or dataset,
        schema=SCHEMA,
        schema_mode="warn",
        resolver="default",
        contradiction="off",
    )


async def drop_dryrun_namespace(graph: SelfGraph, namespace: str) -> int:
    """Delete every node of a throwaway namespace. Refuses anything not named dryrun-*.

    SelfGraph 0.3.0 has no namespace delete, and every node it writes carries `ns`, so this is one
    scoped DETACH DELETE. Returns the number of nodes deleted.
    """
    if not is_dryrun_namespace(namespace):
        raise ValueError(f"refusing to drop {namespace!r}: only {DRYRUN_PREFIX}* namespaces ([a-z0-9-]) are throwaway")
    # HydraDB's Cypher takes only literal property values, so the checked name is inlined.
    count = await graph.run_cypher(f"MATCH (n) WHERE n.ns = '{namespace}' RETURN count(*) AS c")
    await graph.run_cypher(f"MATCH (n) WHERE n.ns = '{namespace}' DETACH DELETE n")
    return int(count.rows[0]["c"]) if count.rows else 0
