"""Probe one local HydraDB node or check isolation in both directions."""
import argparse
import asyncio
import os
from contextlib import AsyncExitStack
from pathlib import Path
from uuid import uuid4

from selfgraph import HydraDBStore

PORTS = {"finmultihopqa": 7687, "finrate": 7688}
ROOT = Path(os.environ.get("HYDRADB_ROOT", Path(__file__).resolve().parents[1] / ".hydradb"))


async def probe(dataset, stores):
    store = stores[dataset]
    namespace = "probe_" + uuid4().hex
    node = "source:probe"
    props = {"id": node, "ns": namespace, "name": dataset}
    try:
        await store.upsert_node(namespace, "Source", node, props)
        found = await store.get_node(namespace, "Source", node)
        if not found or found.get("name") != dataset:
            raise RuntimeError(f"{dataset}: probe read failed")
        for peer, other in stores.items():
            if peer != dataset and await other.get_node(namespace, "Source", node) is not None:
                raise RuntimeError(f"{peer} can read the {dataset} probe")
    finally:
        await store.delete_node(namespace, "Source", node)
    if await store.get_node(namespace, "Source", node) is not None:
        raise RuntimeError(f"{dataset}: probe deletion failed")
    print(f"{dataset}: write/read/delete passed")


async def check(datasets):
    async with AsyncExitStack() as stack:
        stores = {}
        for dataset in datasets:
            token = (ROOT / dataset / "auth-token").read_text().strip()
            uri = f"bolt://127.0.0.1:{PORTS[dataset]}"
            store = HydraDBStore(uri, auth=("neo4j", token))
            stack.push_async_callback(store.close)
            await store.initialize()
            stores[dataset] = store
        for dataset in stores:
            await probe(dataset, stores)
        if len(stores) == 2:
            print("Cross-dataset isolation passed in both directions")
        else:
            print("Single dataset only. Cross-dataset isolation untested.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", choices=PORTS)
    args = parser.parse_args()
    asyncio.run(check([args.dataset] if args.dataset else PORTS))
