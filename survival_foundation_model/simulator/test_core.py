import unittest

import torch

from .core import lognormal_aft_survival, lognormal_aft_time
from .core import observe, piecewise_hazard_integral, piecewise_time
from .core import weibull_hazard_integral, weibull_time


def t(values):
    return torch.tensor(values, dtype=torch.float64)


class ClockTests(unittest.TestCase):
    def test_weibull_known_and_broadcast(self):
        e = t([0, 1, 4])
        eta = t([[0], [4]])
        times = weibull_time(e, t(2), t(2), eta)
        torch.testing.assert_close(times[0], t([0, 2, 4]))
        torch.testing.assert_close(times[1], times[0] * t(-2).exp())
        torch.testing.assert_close(weibull_hazard_integral(times, t(2), t(2), eta),
                                   e.expand_as(times))

    def test_piecewise_knots_tail_and_batched_rates(self):
        cuts, rates = t([2, 3]), t([[1, 2, 4], [2, 1, 2]])[:, None, :]
        e = t([0, 2, 4, 8])
        times = piecewise_time(e, cuts, rates)
        torch.testing.assert_close(times, t([[0, 2, 3, 4], [0, 1, 2, 4.5]]))
        torch.testing.assert_close(piecewise_hazard_integral(times, cuts, rates),
                                   e.expand_as(times))

    def test_one_interval_and_clock_pairing(self):
        event = piecewise_time(t([1, 4, 6]), t([]), t([2]))
        torch.testing.assert_close(event, t([0.5, 2, 3]))
        y, delta = observe(event, t(2))
        torch.testing.assert_close(y, t([0.5, 2, 2]))
        self.assertEqual(delta.tolist(), [True, True, False])
        self.assertEqual(observe(event, t(1))[1].tolist(), [True, False, False])

    def test_survival_curves_cross_not_just_hazards(self):
        h = piecewise_hazard_integral(t([1, 7 / 3, 4]), t([1]),
                                     t([[2, 0.25], [1, 1]])[:, None, :])
        s = (-h).exp()
        self.assertLess(s[0, 0], s[1, 0])
        torch.testing.assert_close(s[0, 1], s[1, 1])
        self.assertGreater(s[0, 2], s[1, 2])

    def test_empirical_survival_known_exponential(self):
        g = torch.Generator().manual_seed(184)
        e = torch.empty(8192, dtype=torch.float64).exponential_(generator=g)
        for times in (weibull_time(e, t(2), t(1), t(0)),
                      piecewise_time(e, t([1]), t([0.5, 0.5]))):
            p = t(-1).exp().item()  # S(2) under rate 1/2
            self.assertLess(abs((times > 2).double().mean().item() - p),
                            5 * (p * (1 - p) / len(e)) ** 0.5)

    def test_lognormal_aft_quantiles_and_time_ratio(self):
        z = t([-1, 0, 1])
        slow = lognormal_aft_time(z, t(2).log(), t(0.7))
        fast = lognormal_aft_time(z, t(0), t(0.7))
        torch.testing.assert_close(slow, 2 * fast)
        torch.testing.assert_close(lognormal_aft_survival(slow, t(2).log(), t(0.7)),
                                   t([0.8413447460685429, 0.5, 0.1586552539314571]))
        with self.assertRaises(ValueError):
            lognormal_aft_time(z, t(0), t(0))

    def test_reject_invalid_inputs(self):
        for cuts, rates in (([2, 1], [1, 1, 1]), ([1], [0, 1]), ([1], [1])):
            with self.assertRaises(ValueError):
                piecewise_time(t(1), t(cuts), t(rates))
        for clock, scale, shape in ((-1, 1, 1), (1, 0, 1), (1, 1, float("nan"))):
            with self.assertRaises(ValueError):
                weibull_time(t(clock), t(scale), t(shape), t(0))

    @unittest.skipUnless(torch.cuda.is_available(), "CUDA unavailable")
    def test_cuda_matches_cpu_on_identical_thresholds(self):
        for fn, args in ((piecewise_time, (t([1, 2, 3]), t([1, 2]), t([1, 2, 4]))),
                         (weibull_time, (t([1, 2, 3]), t(2), t(1.5), t(0.3))),
                         (lognormal_aft_time, (t([-1, 0, 1]), t(2), t(0.7))),
                         (lognormal_aft_survival, (t([0, 2, 3]), t(2), t(0.7)))):
            args = tuple(x.float() for x in args)
            torch.testing.assert_close(fn(*(x.cuda() for x in args)).cpu(), fn(*args))
