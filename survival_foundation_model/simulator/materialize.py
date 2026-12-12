"""Write restartable Parquet shards for the fixed pilot simulator mixture."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import fcntl
import hashlib
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch

from .config import EVENT_FAMILIES, FOLLOWUP_FAMILIES, PREDICTOR_FAMILIES, StudyConfig
from .episode import generate

PATIENTS, FEATURES, QUERIES = 64, 8, 16
MIXTURE = list(itertools.product(PREDICTOR_FAMILIES, EVENT_FAMILIES, FOLLOWUP_FAMILIES))
GIB = 1024 ** 3
RESERVE = 3 * GIB
CALIBRATION_ROWS = 1200


def metadata(studies, seed, shard_size):
    source = Path(__file__).parent
    digest = hashlib.sha256()
    for name in ("config.py", "core.py", "covariates.py", "clocks.py",
                 "episode.py", "seeds.py", "materialize.py"):
        digest.update((source / name).read_bytes())
    return {"version": 1, "studies": studies, "seed": seed, "shard_size": shard_size,
            "patients": PATIENTS, "features": FEATURES, "query_count": QUERIES,
            "mixture": [list(item) for item in MIXTURE], "generator_sha256": digest.hexdigest(),
            "torch": str(torch.__version__), "pyarrow": pa.__version__, "device": "cpu"}


def _sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(tmp, final):
    with tmp.open("rb") as handle:
        os.fsync(handle.fileno())
    tmp.replace(final)
    _sync_dir(final.parent)


def _fixed(values, width):
    return pa.FixedSizeListArray.from_arrays(pa.array(values.reshape(-1)), width)


def write_shard(path, start, stop, seed, *, device="cpu"):
    n = stop - start
    x = np.empty((n, PATIENTS, FEATURES), dtype=np.float32)
    times = np.empty((n, PATIENTS), dtype=np.float32)
    events = np.empty((n, PATIENTS), dtype=np.bool_)
    cats = np.empty((n, FEATURES), dtype=np.bool_)
    for i, study_id in enumerate(range(start, stop)):
        prior, event, followup = MIXTURE[study_id % len(MIXTURE)]
        cfg = StudyConfig(PATIENTS, FEATURES, QUERIES, prior, event, followup)
        ep = generate(cfg, seed=seed, study_id=study_id, namespace="materialize-v1", device=device)
        ctx = PATIENTS - QUERIES
        x[i, :ctx], x[i, ctx:] = ep.inputs.context_x.cpu().numpy(), ep.inputs.query_x.cpu().numpy()
        times[i, :ctx], times[i, ctx:] = ep.inputs.context_time.cpu().numpy(), ep.targets.time.cpu().numpy()
        events[i, :ctx], events[i, ctx:] = ep.inputs.context_event.cpu().numpy(), ep.targets.event.cpu().numpy()
        cats[i] = ep.inputs.categorical.cpu().numpy()
    table = pa.table({
        "study_id": pa.array(np.arange(start, stop, dtype=np.int64)),
        "x_row_major": _fixed(x, PATIENTS * FEATURES),
        "observed_time": _fixed(times, PATIENTS),
        "event": _fixed(events, PATIENTS),
        "categorical": _fixed(cats, FEATURES),
    })
    tmp = path.with_suffix(".partial")
    pq.write_table(table, tmp, compression="zstd", use_dictionary=False,
                   use_byte_stream_split=["x_row_major.list.element",
                                          "observed_time.list.element"])
    _publish(tmp, path)
    return path.stat().st_size


def expected(output, spec):
    for start in range(0, spec["studies"], spec["shard_size"]):
        stop = min(start + spec["shard_size"], spec["studies"])
        yield output / "data" / f"part-{start:09d}-{stop:09d}.parquet", start, stop


def remaining(output, spec):
    missing = []
    for path, start, stop in expected(output, spec):
        if not path.exists():
            missing.append((path, start, stop))
            continue
        parquet = pq.ParquetFile(path)
        ids = parquet.read(columns=["study_id"])["study_id"].to_numpy()
        if not np.array_equal(ids, np.arange(start, stop, dtype=np.int64)):
            raise ValueError(f"invalid study IDs in {path}; inspect before retrying")
    return missing


def _init_worker():
    torch.set_num_threads(1)


def run(output, studies, seed, shard_size, workers, max_shards, estimate_only):
    spec = metadata(studies, seed, shard_size)
    output.mkdir(parents=True, exist_ok=True)
    (output / "data").mkdir(exist_ok=True)
    with (output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = output / "manifest.json"
        if manifest.exists():
            if json.loads(manifest.read_text()) != spec:
                raise ValueError("manifest differs; resume with the same seed, count, shard size and code")
        elif any((output / "data").glob("*.parquet")):
            raise ValueError("existing shards have no manifest")
        missing = remaining(output, spec)
        if not missing:
            print("All shards already complete.", flush=True)
            return 0
        _init_worker()
        probe = output / ".calibration.parquet"
        try:
            measured = write_shard(probe, 0, CALIBRATION_ROWS, seed) / CALIBRATION_ROWS
        finally:
            probe.unlink(missing_ok=True)
            probe.with_suffix(".partial").unlink(missing_ok=True)
        rows = sum(stop - start for _, start, stop in missing)
        required = int(rows * measured * 1.15) + RESERVE
        free = shutil.disk_usage(output).free
        print(json.dumps({"missing_studies": rows, "bytes_per_study": round(measured),
                          "estimated_data_gib": round(rows * measured / GIB, 2),
                          "required_free_gib": round(required / GIB, 2),
                          "available_gib": round(free / GIB, 2)}), flush=True)
        if estimate_only:
            return 0
        if free < required:
            print("Insufficient disk space; no dataset shards written.", file=sys.stderr)
            return 2
        if not manifest.exists():
            tmp = output / ".manifest.partial"
            tmp.write_text(json.dumps(spec, indent=2) + "\n")
            _publish(tmp, manifest)
        jobs = missing[:max_shards] if max_shards is not None else missing
        context = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=context,
                                 initializer=_init_worker) as pool:
            for offset in range(0, len(jobs), workers):
                wave = jobs[offset:offset + workers]
                if shutil.disk_usage(output).free < RESERVE + 4096 * shard_size * len(wave):
                    print("Stopped at disk reserve. Resume with the same command.", file=sys.stderr)
                    return 2
                pending = [pool.submit(write_shard, path, start, stop, seed)
                           for path, start, stop in wave]
                for (path, _, _), future in zip(wave, pending):
                    print(f"{path.name}: {future.result()} bytes", flush=True)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--studies", type=int, default=10_000_000)
    parser.add_argument("--seed", type=int, default=184)
    parser.add_argument("--shard-size", type=int, default=10_000)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-shards", type=int)
    parser.add_argument("--estimate-only", action="store_true")
    args = parser.parse_args()
    if not (1 <= args.studies <= 10_000_000 and 1 <= args.shard_size <= 25_000
            and 1 <= args.workers <= 8 and (args.max_shards is None or args.max_shards > 0)):
        parser.error("invalid study count, shard size, worker count or shard limit")
    return run(args.output, args.studies, args.seed, args.shard_size, args.workers,
               args.max_shards, args.estimate_only)


if __name__ == "__main__":
    sys.exit(main())
