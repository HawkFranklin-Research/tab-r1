"""Generate bounded Parquet batches and checkpoint them to a private Hub dataset."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import fcntl
import hashlib
from importlib.util import find_spec
import json
import multiprocessing
from pathlib import Path
import shutil
import tempfile

from huggingface_hub import CommitOperationAdd, HfApi, constants, hf_hub_download
import numpy as np
import pyarrow.parquet as pq
import torch

from .materialize import RESERVE, _init_worker, expected, metadata, write_shard
from .upload_xet import REPO

STATE = "generation-state.json"


def fingerprint(path):
    with path.open("rb") as handle:
        return {"size": path.stat().st_size, "sha256": hashlib.file_digest(handle, "sha256").hexdigest()}


class Hub:
    def __init__(self):
        self.api = HfApi(token=True)
        self.args = {"repo_id": REPO, "repo_type": "dataset", "token": True}

    def snapshot(self):
        info = self.api.dataset_info(REPO, token=True)
        if not info.private or not info.sha:
            raise RuntimeError("destination must be private and have a readable HEAD")
        files = {f.path: f for f in self.api.list_repo_tree(**self.args, revision=info.sha,
                                                         recursive=True)
                 if hasattr(f, "blob_id")}
        state = None
        if STATE in files:
            # Cache only the small journal, not a second copy of the corpus.
            state = json.loads(Path(hf_hub_download(**self.args, filename=STATE,
                                                    revision=info.sha)).read_text())
        return info.sha, files, state

    def commit(self, head, paths, state):
        ops = [CommitOperationAdd(path_in_repo=name, path_or_fileobj=path)
               for name, path in paths.items()]
        ops.append(CommitOperationAdd(path_in_repo=STATE, path_or_fileobj=encode(state)))
        return self.api.create_commit(**self.args, operations=ops, parent_commit=head,
                                      commit_message=f"Checkpoint {len(state['shards'])} survival shards").oid

    def verify(self, name, record, revision, staging):
        entry, = self.api.get_paths_info(**self.args, paths=[name], revision=revision)
        if entry.size != record["size"] or not entry.xet_hash:
            raise RuntimeError(f"size mismatch or file not stored through Xet: {name}")
        # The compatibility metadata exposes a content SHA-256, unlike the Xet hash.
        if entry.lfs is not None:
            actual = entry.lfs.sha256
        else:
            with tempfile.TemporaryDirectory(dir=staging) as cache:
                fetched = hf_hub_download(**self.args, filename=name, revision=revision,
                                          local_dir=cache)
                actual = fingerprint(Path(fetched))["sha256"]
        if actual != record["sha256"]:
            raise RuntimeError(f"remote checksum mismatch: {name}")


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def stage(path, start, stop, seed, device="cpu"):
    if not path.exists():
        write_shard(path, start, stop, seed, device=device)
    ids = pq.read_table(path, columns=["study_id"])["study_id"].to_numpy()
    if not np.array_equal(ids, np.arange(start, stop)):
        raise ValueError(f"unexpected study IDs in {path}")


def shard_device(start, spec):
    if spec.get("cuda_every") and start // spec["shard_size"] % spec["cuda_every"] == 0:
        return "cuda"
    return "cpu"


def ship(output, spec, hub, pool, batch_shards, max_batches=None, gpu_pool=None):
    jobs = {p.relative_to(output).as_posix(): (p, start, stop)
            for p, start, stop in expected(output, spec)}
    head, files, journal = hub.snapshot()
    remote = {p for p in files if p.startswith("data/")}
    if journal is None:
        journal = {"spec": spec, "shards": {}, "complete": False}
    records = journal["shards"]
    if (journal["spec"] != spec or remote != records.keys() or not remote <= jobs.keys()
            or (journal["complete"] and remote != jobs.keys())):
        raise ValueError("remote manifest or shard inventory differs; refusing to overwrite")
    for name, record in records.items():
        entry = files[name]
        if (entry.size != record["size"] or not entry.xet_hash
                or (entry.lfs is not None and entry.lfs.sha256 != record["sha256"])):
            raise ValueError(f"remote checkpoint mismatch: {name}")
        path = jobs[name][0]
        if path.exists():
            if fingerprint(path) != record:
                raise ValueError(f"staged file disagrees with remote checkpoint: {path}")
            hub.verify(name, record, head, output)
            path.unlink()
    todo = [name for name in jobs if name not in records]
    for batch, offset in enumerate(range(0, len(todo), batch_shards)):
        if max_batches is not None and batch >= max_batches:
            break
        names = todo[offset:offset + batch_shards]
        space = 4096 * sum(jobs[name][2] - jobs[name][1] for name in names)
        if shutil.disk_usage(output).free < RESERVE + 2 * space:
            raise OSError("insufficient staging space; free space and retry")
        futures = []
        for name in names:
            device = shard_device(jobs[name][1], spec)
            executor = gpu_pool if device == "cuda" else pool
            futures.append(executor.submit(stage, *jobs[name], spec["seed"], device))
        for future in futures:
            future.result()
        paths = {name: jobs[name][0] for name in names}
        new_records = {name: fingerprint(path) for name, path in paths.items()}
        updated = records | new_records
        head = hub.commit(head, paths, {"spec": spec, "shards": updated, "complete": False})
        for name, path in paths.items():
            hub.verify(name, new_records[name], head, output)
            path.unlink()
        records = updated
        print(f"Verified {len(records)}/{len(jobs)} shards at {head}", flush=True)
    if records.keys() == jobs.keys() and not journal["complete"]:
        hub.commit(head, {}, {"spec": spec, "shards": records, "complete": True})
    return len(records), len(jobs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--studies", type=int, default=10_000_000)
    parser.add_argument("--seed", type=int, default=184)
    parser.add_argument("--shard-size", type=int, default=10_000)
    parser.add_argument("--batch-shards", type=int, default=10)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--cuda-every", type=int, help="assign every Nth shard to one CUDA worker")
    parser.add_argument("--max-batches", type=int)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if (not 1 <= args.studies <= 10_000_000 or not 1 <= args.shard_size <= 25_000
            or not 1 <= args.batch_shards <= 16 or not 1 <= args.workers <= 12
            or (args.max_batches is not None and args.max_batches < 1)
            or (args.cuda_every is not None and args.cuda_every < 2)):
        parser.error("invalid study, shard, batch or worker count")
    if not args.execute:
        print(encode({"repo": REPO, "studies": args.studies, "workers": args.workers,
                      "shard_size": args.shard_size, "batch_shards": args.batch_shards,
                      "cuda_every": args.cuda_every, "execute": False}).decode(), end="")
        return
    if constants.HF_HUB_DISABLE_XET or find_spec("hf_xet") is None:
        parser.error("Xet must be enabled and hf_xet installed")
    output = args.output.resolve()
    if output.is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("staging must be outside the Git checkout")
    (output / "data").mkdir(parents=True, exist_ok=True)
    spec = metadata(args.studies, args.seed, args.shard_size)
    if args.cuda_every:
        if not torch.cuda.is_available():
            parser.error("CUDA requested but unavailable")
        spec.update(device="hybrid", cuda_every=args.cuda_every, cuda_version=torch.version.cuda,
                    gpu=torch.cuda.get_device_name())
    with (output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        local_state = output / "staging-spec.json"
        if local_state.exists():
            if json.loads(local_state.read_text()) != spec:
                parser.error("local staging belongs to another run")
        elif any((output / "data").iterdir()):
            parser.error("staging directory is not empty and has no staging spec")
        else:
            from .materialize import _publish

            tmp = local_state.with_suffix(".partial")
            tmp.write_bytes(encode(spec))
            _publish(tmp, local_state)
        with ProcessPoolExecutor(max_workers=args.workers,
                                 mp_context=multiprocessing.get_context("spawn"),
                                 initializer=_init_worker) as pool, ProcessPoolExecutor(
                                     max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                                     initializer=_init_worker) as gpu_pool:
            done, total = ship(output, spec, Hub(), pool, args.batch_shards, args.max_batches,
                               gpu_pool if args.cuda_every else None)
    print(f"Verified {done}/{total} shards.")


if __name__ == "__main__":
    main()
