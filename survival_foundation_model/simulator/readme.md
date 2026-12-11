# Synthetic survival study generator

One training example is a **study**, not a patient. Generate a predictor table, draw latent event and follow-up clocks, and show the model only the information available in a right-censored cohort. This folder is independent of the cancer manuscript.

- [plan.md](plan.md): implementation order, interfaces, tests, scientific checks and scale-up gates for the next agent.
- [core.py](core.py): batched PyTorch sampling and oracle curves for Weibull proportional hazards, piecewise-constant hazards and log-normal accelerated failure time (AFT), plus the observation rule. No data downloads, training or implicit random draws.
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

The smoke generates one 64-patient study for each of the 12 combinations of predictor, event and follow-up mechanisms and writes no data. The benchmark checks episode delivery (not training throughput). The local DAG prior is a prototype, not the TabICL adapter. Independent `simsurv` validation, the real-cohort realism audit, and training remain follow-up work.

If CUDA reports that `libnvrtc-builtins` cannot be opened during the AFT survival calculation, make the NVIDIA NVRTC library directory for the installed PyTorch CUDA version visible to the dynamic linker before running Python. In the local CUDA 13 Python environment this was `nvidia/cu13/lib` inside site-packages, prepended to `LD_LIBRARY_PATH`.
