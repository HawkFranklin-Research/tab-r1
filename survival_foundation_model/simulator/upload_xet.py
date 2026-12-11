"""Upload an intact materialized dataset using the Hugging Face Xet client."""

import argparse
import fcntl
from importlib.util import find_spec
import json
from pathlib import Path

from .materialize import expected, remaining

REPO = "HawkFranklin-Research/synthetic-survival-studies"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    manifest = args.output / "manifest.json"
    if not manifest.is_file():
        parser.error("no materialized dataset manifest")
    with (args.output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        spec = json.loads(manifest.read_text())
        if remaining(args.output, spec):
            parser.error("dataset incomplete; resume generation before uploading")
        files = [path for path, _, _ in expected(args.output, spec)]
        if set((args.output / "data").glob("*.parquet")) != set(files):
            parser.error("unexpected Parquet files in data directory")
        print(json.dumps({"destination": REPO, "shards": len(files), "studies": spec["studies"],
                          "bytes": sum(p.stat().st_size for p in files),
                          "upload_requested": args.execute}), flush=True)
        if not args.execute:
            return
        from huggingface_hub import HfApi, constants

        if constants.HF_HUB_DISABLE_XET or find_spec("hf_xet") is None:
            parser.error("Xet must be enabled and hf_xet installed")
        api = HfApi()
        info = api.dataset_info(REPO, token=True)
        if info.private is not True:
            parser.error("destination must be private")
        api.upload_large_folder(repo_id=REPO, repo_type="dataset", folder_path=args.output,
                                allow_patterns=["manifest.json", "data/*.parquet"],
                                num_workers=3, token=True)


if __name__ == "__main__":
    main()
