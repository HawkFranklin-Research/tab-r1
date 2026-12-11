"""Bounded end-to-end check only; does not train or write generated data."""

import argparse
import itertools
import json
import time

import torch

from .config import EVENT_FAMILIES, FOLLOWUP_FAMILIES, PREDICTOR_FAMILIES, StudyConfig
from .episode import generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--seed", type=int, default=184)
    args = parser.parse_args()
    torch.set_num_threads(1)
    if args.device == "cuda":
        if not torch.cuda.is_available():
            parser.error("CUDA unavailable")
        torch.cuda.synchronize()
    start = time.perf_counter()
    results = []
    mechanisms = itertools.product(PREDICTOR_FAMILIES, EVENT_FAMILIES, FOLLOWUP_FAMILIES)
    for i, (prior, event, followup) in enumerate(mechanisms):
        cfg = StudyConfig(patients=64, features=8, query_count=16,
                          predictors=prior, event=event, followup=followup)
        episode = generate(cfg, seed=args.seed, study_id=i, device=args.device, diagnostics=True)
        truth = episode.truth
        s = truth.survival(episode.inputs.query_x.new_tensor([0, 1, 3, 5]))
        if not torch.all((0 <= s) & (s <= 1)) or not torch.all(s.diff(dim=-1) <= 0):
            raise RuntimeError(f"invalid survival curve in study {i}")
        if not torch.equal(s[:, 0], torch.ones_like(s[:, 0])):
            raise RuntimeError(f"S(0) must equal one in study {i}")
        events = episode.inputs.context_event.sum().item() + episode.targets.event.sum().item()
        results.append({"predictors": prior, "event": event, "followup": followup,
                        "events": events})
    if args.device == "cuda":
        torch.cuda.synchronize()
    print(json.dumps({"device": args.device, "seed": args.seed, "studies": len(results),
                      "patients": 64 * len(results), "mechanisms": results,
                      "seconds": round(time.perf_counter() - start, 3)}))


if __name__ == "__main__":
    main()
