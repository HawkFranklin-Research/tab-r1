# Synthetic survival study generator

One training example is a **study**, not a patient. Generate a predictor table, draw latent event and follow-up clocks, and show the model only the information available in a right-censored cohort. This folder is independent of the cancer manuscript.

- [plan.md](plan.md): implementation order, interfaces, tests, scientific checks and scale-up gates for the next agent.
- [core.py](core.py): batched PyTorch inverse and forward cumulative hazards for Weibull proportional hazards and piecewise-constant hazards, plus the observation rule. No data downloads, training or implicit random draws.
- [test_core.py](test_core.py): analytic, empirical, boundary and optional CUDA tests.
- [Parent study design](../STUDY_DESIGN.md): how the simulator feeds the TabFM-style model and locked real-data benchmark.

From the repository root, with Python and PyTorch installed:

```sh
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python -m unittest -v survival_foundation_model.simulator.test_core
```

The clocks work now; the covariate generator, episode stream, realism audit, benchmarks and training pipeline are planned, not implemented here.
