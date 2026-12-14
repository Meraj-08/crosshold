"""SUPPLEMENTARY DR-QA pipeline check. Never enables a live transport."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.generation.run import run
from evaluation.finrate.score import FROZEN, RESULTS, score


def main():
    os.environ["CROSSHOLD_ROOT"] = str(ROOT)
    tasks = json.loads((FROZEN / "tasks.json").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        # The shared runner accepts a split, so project only DR IDs into its temporary input.
        root = Path(tmp)
        (root / "data").symlink_to(ROOT / "data", target_is_directory=True)
        frozen = root / "datasets/finrate/frozen"
        frozen.mkdir(parents=True)
        for split, expected in [("dev", 13), ("test", 244)]:
            name = split + "_ids.json"
            ids = [q for q in json.loads((FROZEN / name).read_bytes()) if tasks[q] == "DR-QA"]
            if len(ids) != expected:
                raise ValueError("unexpected DR population")
            (frozen / name).write_text(json.dumps(ids))
            arm = "standin_supplementary_dr_" + split
            manifest = run(dataset="finrate", split=split, arm=arm, root=root, out_root=ROOT,
                           cache_root=ROOT / ".cache/finrate-smoke", allow_api_calls=False)
            if not manifest["complete"] or not manifest["stand_in"] or manifest["this_run"]["paid_usd"]:
                raise RuntimeError("stand-in check failed")
            report = score(split, [arm], dr_only=True)
            if report["groups"]["all"]["arms"][arm]["missing"]:
                raise RuntimeError("missing DR answers")
            (RESULTS / arm / "smoke.json").write_text(json.dumps(report, indent=2) + "\n")
            print(f"SUPPLEMENTARY DR-QA {split}: {len(ids)} pipeline records, no benchmark result")


if __name__ == "__main__":
    main()
