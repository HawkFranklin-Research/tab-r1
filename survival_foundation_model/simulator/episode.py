from dataclasses import dataclass

import torch
from torch import Tensor

from .clocks import event_clock, followup_clock
from .config import StudyConfig
from .core import (
    lognormal_aft_survival, observe, piecewise_hazard_integral, weibull_hazard_integral,
)
from .covariates import predictors
from .seeds import stream_rng


@dataclass
class ModelInputs:
    context_x: Tensor
    context_time: Tensor
    context_event: Tensor
    query_x: Tensor
    categorical: Tensor


@dataclass
class QueryTargets:
    time: Tensor
    event: Tensor


@dataclass
class Truth:
    event_time: Tensor
    censor_time: Tensor
    query_indices: Tensor
    family: str
    params: tuple[Tensor, ...]

    def survival(self, horizons: Tensor) -> Tensor:
        if horizons.ndim != 1:
            raise ValueError("expected a vector of horizons")
        if self.family == "lognormal_aft":
            mu, sigma = self.params
            return lognormal_aft_survival(horizons, mu[:, None], sigma)
        if self.family == "weibull":
            scale, shape, eta = self.params
            h = weibull_hazard_integral(horizons, scale, shape, eta[:, None])
        else:
            cuts, rates = self.params
            h = piecewise_hazard_integral(horizons, cuts, rates[:, None, :])
        return (-h).exp()


@dataclass
class Episode:
    inputs: ModelInputs
    targets: QueryTargets
    truth: Truth | None


def generate(cfg: StudyConfig, *, seed: int, study_id: int, namespace="pilot",
             device="cpu", dtype=torch.float32, diagnostics=False) -> Episode:
    def rng(component):
        return stream_rng(seed, namespace, study_id, component, device)

    x, categorical = predictors(cfg.patients, cfg.features, cfg.predictors,
                                 rng("predictors"), device, dtype)
    event_time, params = event_clock(x, cfg, rng("risk"), rng("event"))
    censor_time = followup_clock(x, cfg.followup, rng("recruitment"), rng("dropout"))
    time, event = observe(event_time, censor_time)
    order = torch.randperm(cfg.patients, generator=rng("split"), device=device)
    ctx, query = order[:-cfg.query_count], order[-cfg.query_count:]
    truth = Truth(event_time, censor_time, query, cfg.event, params) if diagnostics else None
    return Episode(ModelInputs(x[ctx], time[ctx], event[ctx], x[query], categorical),
                   QueryTargets(time[query], event[query]), truth)
