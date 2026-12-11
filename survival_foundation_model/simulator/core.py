"""Right-censored, single-event simulation kernels. No implicit RNG or device moves."""

import torch
from torch import Tensor


def _inputs(*xs: Tensor) -> None:
    for x in xs:
        if x.device != xs[0].device or x.dtype != xs[0].dtype:
            raise ValueError("all inputs must share a device and dtype")
        if x.dtype not in (torch.float32, torch.float64):
            raise ValueError("use float32 or float64 for survival clocks")
        if not torch.isfinite(x).all():
            raise ValueError("inputs must be finite")


def _weibull(clock: Tensor, scale: Tensor, shape: Tensor, eta: Tensor) -> None:
    _inputs(clock, scale, shape, eta)
    if (clock < 0).any() or (scale <= 0).any() or (shape <= 0).any():
        raise ValueError("clock must be nonnegative, scale and shape positive")


def weibull_time(e: Tensor, scale: Tensor, shape: Tensor, eta: Tensor) -> Tensor:
    """Invert H(t|x) = (t/scale)**shape * exp(eta); e is an Exp(1) draw."""
    _weibull(e, scale, shape, eta)
    return (scale.log() + (e.log() - eta) / shape).exp()


def weibull_hazard_integral(t: Tensor, scale: Tensor, shape: Tensor, eta: Tensor) -> Tensor:
    """Cumulative hazard, not instantaneous hazard. S(t|x) = exp(-H(t|x))."""
    _weibull(t, scale, shape, eta)
    return (shape * (t.log() - scale.log()) + eta).exp()


def lognormal_aft_time(z: Tensor, mu: Tensor, sigma: Tensor) -> Tensor:
    """Sample log(T) = mu + sigma * z with an explicit standard normal draw."""
    _inputs(z, mu, sigma)
    if (sigma <= 0).any():
        raise ValueError("sigma must be positive")
    return (mu + sigma * z).exp()


def lognormal_aft_survival(t: Tensor, mu: Tensor, sigma: Tensor) -> Tensor:
    """S(t) in the log-normal AFT model; erfc avoids subtracting a CDF from 1."""
    _inputs(t, mu, sigma)
    if (t < 0).any() or (sigma <= 0).any():
        raise ValueError("time must be nonnegative and sigma positive")
    return 0.5 * torch.special.erfc((t.log() - mu) / sigma / 2**0.5)


def _piecewise(clock: Tensor, cuts: Tensor, rates: Tensor) -> None:
    _inputs(clock, cuts, rates)
    if cuts.ndim != 1 or rates.ndim == 0 or rates.shape[-1] != cuts.numel() + 1:
        raise ValueError("need K-1 shared interior cuts and K rates on the last axis")
    if (cuts <= 0).any() or (cuts[1:] <= cuts[:-1]).any():
        raise ValueError("cuts must be positive and strictly increasing")
    if (rates <= 0).any() or (clock < 0).any():
        raise ValueError("rates must be positive, clocks nonnegative")


def piecewise_time(e: Tensor, cuts: Tensor, rates: Tensor) -> Tensor:
    """Exact inverse cumulative hazard; the last interval extends to infinity."""
    _piecewise(e, cuts, rates)
    starts = torch.cat((cuts.new_zeros(1), cuts))
    end_h = (rates[..., :-1] * starts.diff()).cumsum(dim=-1)
    start_h = torch.cat((torch.zeros_like(rates[..., :1]), end_h), dim=-1)
    idx = (e.unsqueeze(-1) >= end_h).sum(dim=-1, keepdim=True)
    leading = idx.shape[:-1]
    rate = rates.expand(*leading, rates.shape[-1]).gather(-1, idx).squeeze(-1)
    h0 = start_h.expand(*leading, rates.shape[-1]).gather(-1, idx).squeeze(-1)
    return starts[idx.squeeze(-1)] + (e - h0) / rate


def piecewise_hazard_integral(t: Tensor, cuts: Tensor, rates: Tensor) -> Tensor:
    """Sum rate times exposure in each interval; leading axes broadcast."""
    _piecewise(t, cuts, rates)
    starts = torch.cat((cuts.new_zeros(1), cuts))
    exposure = (t.unsqueeze(-1) - starts).clamp_min(0)
    bounded = torch.minimum(exposure[..., :-1], starts.diff())
    return (rates * torch.cat((bounded, exposure[..., -1:]), dim=-1)).sum(dim=-1)


def observe(event: Tensor, censor: Tensor) -> tuple[Tensor, Tensor]:
    """Return follow-up and bool event flag. An exact tie is an observed event."""
    _inputs(event, censor)
    if (event < 0).any() or (censor < 0).any():
        raise ValueError("durations cannot be negative")
    return torch.minimum(event, censor), event <= censor
