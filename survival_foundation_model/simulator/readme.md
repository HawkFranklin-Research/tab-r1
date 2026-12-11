# Synthetic survival study generator

One training example is a **study**, not a patient. Generate a predictor table, draw latent event and follow-up clocks, and show the model only the information available in a right-censored cohort. This folder is independent of the cancer manuscript.

- [plan.md](plan.md): implementation order, interfaces, tests, scientific checks and scale-up gates for the next agent.
- [core.py](core.py): batched PyTorch inverse and forward cumulative hazards for Weibull proportional hazards and piecewise-constant hazards, plus the observation rule. No data downloads, training or implicit random draws.
- [episode.py](episode.py) and [stream.py](stream.py): replayable study generation with separate model inputs, query targets and optional oracle data.
- [test_core.py](test_core.py) and [test_episode.py](test_episode.py): mathematical and integration tests.
- [Parent study design](../STUDY_DESIGN.md): how the simulator feeds the TabFM-style model and locked real-data benchmark.

From the repository root, with Python and PyTorch installed:

```sh
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python -m unittest discover -s survival_foundation_model/simulator -t . -v
python -m survival_foundation_model.simulator.smoke --device cpu
python -m survival_foundation_model.simulator.smoke --device cuda
python -m survival_foundation_model.simulator.bench --studies 8 --patients 64
```

The smoke generates eight 64-patient studies and writes no data. The benchmark checks episode delivery (not training throughput). The local DAG prior is a prototype, not the TabICL adapter. Independent `simsurv` validation, the real-cohort realism audit, and training remain follow-up work.
