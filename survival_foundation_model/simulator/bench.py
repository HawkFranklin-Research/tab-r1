"""Compare pilot episode delivery paths without training or persisting data."""

import argparse
import json
import time
from dataclasses import fields

import torch

from .config import StudyConfig
from .stream import episodes


def measure(mode, cfg, count, seed):
    uses_cuda = mode != "cpu"
    device = "cuda" if mode == "cuda" else "cpu"

    def run(study_ids):
        events = torch.zeros((), dtype=torch.int64, device="cuda" if uses_cuda else "cpu")
        for episode in episodes(cfg, study_ids, seed=seed, device=device):
            if mode == "cpu-transfer":
                for record in (episode.inputs, episode.targets):
                    for field in fields(record):
                        setattr(record, field.name, getattr(record, field.name).to("cuda"))
            events += episode.inputs.context_event.sum() + episode.targets.event.sum()
        return events

    run(range(-2, 0))
    if uses_cuda:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    observed = run(range(count)).item()
    seconds = time.perf_counter() - start
    return {"mode": mode, "studies_per_s": count / seconds,
            "patients_per_s": count * cfg.patients / seconds,
            "events_per_s": observed / seconds, "events": observed,
            "cuda_peak_bytes": torch.cuda.max_memory_allocated() if uses_cuda else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--studies", type=int, default=8)
    parser.add_argument("--patients", type=int, default=64)
    parser.add_argument("--seed", type=int, default=184)
    args = parser.parse_args()
    if not (1 <= args.studies <= 64 and 8 <= args.patients <= 512):
        parser.error("pilot bounds: 1-64 studies, 8-512 patients per study")
    torch.set_num_threads(1)
    cfg = StudyConfig(patients=args.patients, query_count=args.patients // 4,
                      event="piecewise", followup="dropout")
    gpu = torch.cuda.is_available()
    modes = ["cpu", "cpu-transfer", "cuda"] if gpu else ["cpu"]
    print(json.dumps({"studies": args.studies, "patients_per_study": args.patients,
                      "seed": args.seed, "cpu_threads": torch.get_num_threads(),
                      "gpu": torch.cuda.get_device_name() if gpu else None,
                      "runs": [measure(m, cfg, args.studies, args.seed) for m in modes]}))


if __name__ == "__main__":
    main()
