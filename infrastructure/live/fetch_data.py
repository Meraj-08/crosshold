"""Download the live server's data from a PRIVATE Hugging Face dataset into a directory. The token comes from the
HF_TOKEN environment variable (a host secret) and is never printed. Usage: fetch_data.py <owner/dataset> <dest>"""
import os, sys

from huggingface_hub import snapshot_download

repo, dest = sys.argv[1], sys.argv[2]
if not os.environ.get("HF_TOKEN"):
    sys.exit("HF_TOKEN is not set: the data repository is private")
snapshot_download(repo_id=repo, repo_type="dataset", local_dir=dest, token=os.environ["HF_TOKEN"])
print(f"data ready in {dest}")
