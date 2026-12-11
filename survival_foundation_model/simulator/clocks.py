import torch

from .core import lognormal_aft_time, piecewise_time, weibull_time


def event_clock(x, cfg, parameter_rng, event_rng):
    support = torch.randperm(x.shape[1] - 2, generator=parameter_rng, device=x.device)[:3]
    beta = x.new_empty(len(support)).uniform_(-1, 1, generator=parameter_rng)
    strength = {"null": 0.0, "weak": 0.2, "moderate": 0.8}[cfg.signal]
    eta = strength * (x[:, support].tanh() @ beta)
    base, shape = x.new_empty(2).uniform_(0, 1, generator=parameter_rng)
    if cfg.event == "lognormal_aft":
        mu, sigma = (2 + 4 * base).log() - eta, 0.4 + shape
        z = x.new_empty(len(x)).normal_(generator=event_rng)
        return lognormal_aft_time(z, mu, sigma), (mu, sigma)
    e = x.new_empty(len(x)).exponential_(generator=event_rng)
    if cfg.event == "weibull":
        scale, shape = 2 + 4 * base, 0.65 + 1.6 * shape
        return weibull_time(e, scale, shape, eta), (scale, shape, eta)
    cuts = x.new_tensor([1.0, 3.0])
    log_base = x.new_empty(3).uniform_(-2.4, -0.6, generator=parameter_rng)
    directions = x.new_empty(3).uniform_(-1, 1, generator=parameter_rng)
    rates = (log_base + eta[:, None] * directions).exp()
    return piecewise_time(e, cuts, rates), (cuts, rates)


def followup_clock(x, mechanism, recruitment_rng, dropout_rng):
    entry = x.new_empty(len(x)).uniform_(0, 2, generator=recruitment_rng)
    closure = x.new_empty(()).uniform_(2.5, 8, generator=recruitment_rng)
    c = closure - entry
    if mechanism == "dropout":
        rate = (-2 + 0.9 * x[:, 0].tanh()).exp()
        dropout = x.new_empty(len(x)).exponential_(generator=dropout_rng) / rate
        c = torch.minimum(c, dropout)
    return c
