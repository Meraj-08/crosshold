"""What every run records about itself, so a result can be traced to the code, the prompts, the models
and the inputs that produced it (docs/TEAM_PLAN.md section 6).

A run manifest is a JSON file written beside the run's output. Whatever the run (ingest, answer
generation, scoring, evaluation), it carries the same blocks, built here:

    engine        the commit of this code, and whether engine/ had uncommitted changes
    environment   the Python version, the pinned package versions and the checksum of uv.lock
    frozen        the frozen id files of the dataset, each with its checksum
    inputs        every other file the run read, each with its checksum
    prompts       each prompt in full, with its checksum
    models        the model ids used
    settings      what the run was asked to do

Paths are written relative to the data root, never absolute, so a manifest carries no home directory.
Standard library only. This module never opens the gold passages: evaluator code adds their checksum.
"""
import datetime, hashlib, json, os, platform, subprocess
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FROZEN_FILES = ("manifest.json", "companies.json", "dev_ids.json", "retrieval_ids.json", "test_ids.json")  # not the gold
PACKAGES = ("anthropic", "selfgraph", "kuzu", "pydantic", "pandas", "pyarrow", "numpy", "fastapi")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def portable(path, root):
    """`path` relative to `root`, or to this repository, or failing both its last three parts. Never absolute."""
    path = Path(path).resolve()
    for base in (Path(root).resolve(), ROOT):
        try:
            return path.relative_to(base).as_posix()
        except ValueError:
            continue
    return Path(*path.parts[-3:]).as_posix()


def file_record(path, root):
    """{"path", "sha256"} for a file the run read, or None if it is not there."""
    path = Path(path)
    return {"path": portable(path, root), "sha256": sha256(path)} if path.is_file() else None


def engine_state(code=ROOT):
    """{"commit", "dirty"}: the commit of this code and whether engine/ has uncommitted changes.
    Both None outside a git checkout."""
    try:
        git = lambda *args: subprocess.run(["git", "-C", str(code), *args], capture_output=True, text=True, check=True).stdout
        return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(git("status", "--porcelain", "--", "engine").strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def environment(code=ROOT):
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
    lock = Path(code) / "uv.lock"
    return {"python": platform.python_version(), "packages": packages, "uv_lock_sha256": sha256(lock) if lock.is_file() else None}


def frozen_files(root, dataset):
    """{file name: {"path", "sha256"}} for the frozen id files that exist. The gold passages are left out."""
    frozen = Path(root) / "datasets" / dataset / "frozen"
    return {name: record for name in FROZEN_FILES if (record := file_record(frozen / name, root))}


def prompt_record(parts, sha=None):
    """A prompt in full with its checksum. `parts` is {"system": ..., "user_template": ..., ...}.
    `sha` is the checksum the code itself computes, when it has one; otherwise it is taken over the parts."""
    return {"sha256": sha or text_sha256(json.dumps(parts, sort_keys=True)), **parts}


def write(path, manifest):
    """Write a manifest atomically: a reader never sees half of one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=1) + "\n")
    os.replace(tmp, path)
    return manifest
