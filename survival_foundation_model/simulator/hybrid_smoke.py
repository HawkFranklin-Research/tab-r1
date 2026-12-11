"""Run a bounded simulation smoke with independent CPU and CUDA processes."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import itertools
import json
import multiprocessing
import time

import torch

from .config import EVENT_FAMILIES, FOLLOWUP_FAMILIES, PREDICTOR_FAMILIES, StudyConfig
from .episode import generate


def _init(barrier):
    global _start_barrier
    _start_barrier = barrier
    torch.set_num_threads(1)


def _run_worker(device, ids, seed, patients):
    combinations = tuple(itertools.product(PREDICTOR_FAMILIES, EVENT_FAMILIES,
                                           FOLLOWUP_FAMILIES))
    if device == "cuda":
        torch.cuda.synchronize()
    _start_barrier.wait(timeout=60)
    start = time.perf_counter()
    events = 0
    for study_id in ids:
        prior, event, followup = combinations[study_id % len(combinations)]
        cfg = StudyConfig(patients=patients, query_count=patients // 4,
                          predictors=prior, event=event, followup=followup)
        episode = generate(cfg, seed=seed, namespace="hybrid-smoke", study_id=study_id,
                           device=device, diagnostics=True)
        survival = episode.truth.survival(episode.inputs.query_x.new_tensor([0, 1, 3, 5]))
        if (episode.inputs.query_x.device.type != device
                or not ((survival >= 0) & (survival <= 1)).all()
                or not (survival.diff(dim=-1) <= 0).all()
                or not (survival[:, 0] == 1).all()):
            raise RuntimeError(f"invalid output for study {study_id} on {device}")
        events += episode.inputs.context_event.sum().item() + episode.targets.event.sum().item()
    if device == "cuda":
        torch.cuda.synchronize()
    return {"device": device, "ids": list(ids), "events": events,
            "start": start, "finish": time.perf_counter()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu-workers", type=int, default=2)
    parser.add_argument("--studies-per-worker", type=int, default=12)
    parser.add_argument("--patients", type=int, default=64)
    parser.add_argument("--seed", type=int, default=184)
    args = parser.parse_args()
    if not (1 <= args.cpu_workers <= 8 and 1 <= args.studies_per_worker <= 64
            and 8 <= args.patients <= 512):
        parser.error("smoke bounds: 1-8 CPU workers, 1-64 studies per worker, 8-512 patients")
    if not torch.cuda.is_available():
        parser.error("CUDA is required for this hybrid smoke")
    context = multiprocessing.get_context("spawn")
    devices = ["cpu"] * args.cpu_workers + ["cuda"]
    barrier = context.Barrier(len(devices))
    count = args.studies_per_worker
    with ProcessPoolExecutor(max_workers=len(devices), mp_context=context,
                             initializer=_init, initargs=(barrier,)) as pool:
        jobs = [pool.submit(_run_worker, device, range(i * count, (i + 1) * count),
                            args.seed, args.patients) for i, device in enumerate(devices)]
        results = [job.result() for job in jobs]
    ids = [i for worker in results for i in worker["ids"]]
    if sorted(ids) != list(range(len(devices) * count)):
        raise RuntimeError("duplicate or missing study IDs")
    overlap = min(w["finish"] for w in results) - max(w["start"] for w in results)
    if overlap <= 0:
        raise RuntimeError("workers did not overlap")
    wall = max(w["finish"] for w in results) - min(w["start"] for w in results)
    for worker in results:
        worker["seconds"] = round(worker.pop("finish") - worker.pop("start"), 4)
    print(json.dumps({"studies": len(ids), "patients": len(ids) * args.patients,
                      "overlap_seconds": round(overlap, 4), "work_seconds": round(wall, 4),
                      "workers": results}))


if __name__ == "__main__":
    main()
