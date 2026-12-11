import unittest
from dataclasses import replace

import torch

from .config import EVENT_FAMILIES, PREDICTOR_FAMILIES, StudyConfig
from .core import observe
from .episode import generate
from .stream import episodes


class Episodes(unittest.TestCase):
    def test_replay_and_namespace(self):
        cfg = StudyConfig(predictors="graph")
        a, b = episodes(cfg, [8, 2], seed=1)
        b2, a2 = episodes(cfg, [2, 8], seed=1)
        torch.testing.assert_close(a.inputs.context_x, a2.inputs.context_x)
        torch.testing.assert_close(b.targets.time, b2.targets.time)
        other = generate(cfg, seed=1, study_id=8, namespace="heldout")
        self.assertFalse(torch.equal(a.inputs.context_x, other.inputs.context_x))
        self.assertIsNone(a.truth)

    def test_followup_changes_only_observation(self):
        for prior in PREDICTOR_FAMILIES:
            for family in EVENT_FAMILIES:
                with self.subTest(prior=prior, family=family):
                    cfg = StudyConfig(predictors=prior, event=family)
                    a = generate(cfg, seed=7, study_id=1, diagnostics=True)
                    b = generate(replace(cfg, followup="dropout"), seed=7, study_id=1,
                                 diagnostics=True)
                    torch.testing.assert_close(a.truth.event_time, b.truth.event_time)
                    torch.testing.assert_close(a.inputs.query_x, b.inputs.query_x)
                    torch.testing.assert_close(a.truth.query_indices, b.truth.query_indices)
                    self.assertTrue((b.truth.censor_time <= a.truth.censor_time).all())
                    y, delta = observe(b.truth.event_time, b.truth.censor_time)
                    torch.testing.assert_close(y[b.truth.query_indices], b.targets.time)
                    torch.testing.assert_close(delta[b.truth.query_indices], b.targets.event)

    def test_null_signal_and_no_query_labels_in_inputs(self):
        cfg = StudyConfig(predictors="graph", event="piecewise", signal="null")
        episode = generate(cfg, seed=7, study_id=1, diagnostics=True)
        s = episode.truth.survival(torch.tensor([0., 1., 3., 5.]))
        torch.testing.assert_close(s, s[:1].expand_as(s))
        self.assertEqual(set(vars(episode.inputs)), {
            "context_x", "context_time", "context_event", "query_x", "categorical"
        })
        before = episode.inputs.context_time.clone()
        episode.targets.time.fill_(float("nan"))
        torch.testing.assert_close(before, episode.inputs.context_time)

    def test_invalid_config(self):
        with self.assertRaises(ValueError):
            StudyConfig(query_count=128)
        with self.assertRaises(ValueError):
            StudyConfig(event="unknown")
