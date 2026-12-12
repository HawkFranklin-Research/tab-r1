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
python -m survival_foundation_model.simulator.hybrid_smoke
```

The smoke generates one 64-patient study for each of the 12 combinations of predictor, event and follow-up mechanisms and writes no data. The benchmark checks episode delivery (not training throughput). The local DAG prior is a prototype, not the TabICL adapter. Independent `simsurv` validation, the real-cohort realism audit, and training remain follow-up work.

If CUDA reports that `libnvrtc-builtins` cannot be opened during the AFT survival calculation, make the NVIDIA NVRTC library directory for the installed PyTorch CUDA version visible to the dynamic linker before running Python. In the local CUDA 13 Python environment this was `nvidia/cu13/lib` inside site-packages, prepended to `LD_LIBRARY_PATH`.

The hybrid smoke starts two single-threaded CPU processes and one CUDA process by default. Each generates 12 disjoint studies; the check requires overlapping worker execution and validates all study IDs and oracle curves. It does not write data, balance task load, or measure sustained throughput.

## Materialize and upload

The writer uses bounded Parquet shards, one row per study, with the first 48 patients as context and the last 16 as queries. Each row stores 64 x 8 float32 predictors in row-major order, observed times and event flags, and an 8-column categorical mask. **Do not feed the query outcomes to the model.** The manifest pins the 12-setting pilot mixture and software versions. This is the current prototype distribution, not the final TabICL-based research prior.

```sh
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
OUT=/path/on/a/volume/with/enough/free/space
python -m survival_foundation_model.simulator.materialize --output "$OUT" --estimate-only
python -m survival_foundation_model.simulator.materialize --output "$OUT"
python -m survival_foundation_model.simulator.upload_xet --output "$OUT"
python -m survival_foundation_model.simulator.upload_xet --output "$OUT" --execute
```

Run the same generation command again to resume. Completed shards are published by atomic rename only after a sync; unfinished `.partial` files are ignored and overwritten. Resume validates completed study IDs and refuses changes to the generation recipe. The writer checks free space first with measured compression, a 15% margin and a 3 GiB reserve. Workers write one shard at a time; the entire corpus is never resident in RAM.

Upload is separate, defaults to dry run, and requires a complete dataset. To execute, use a locally configured Hugging Face write credential (`HF_TOKEN` or the Hugging Face CLI credential store), with `hf_xet` enabled. The uploader verifies the destination is private and uses the Hub client, not Git LFS. Repeat the upload command after an interrupted transfer to reuse the Hub client's local progress cache. It does not delete any local shards.

## Bounded staging to Xet

Use the staged runner instead of full local materialization if disk space is limited. The previous HDD run stopped after 3.54 million logged studies following a device I/O failure; no shards were uploaded. This workflow starts fresh from study zero when the private Hub repository is empty. It does not read that HDD.

```sh
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
OUT=/home/prime/Documents/g3/tab-r1-data/xet-stage
python -m survival_foundation_model.simulator.staged_xet --output "$OUT"
# Only after approval and credential/quota checks; pilot the first production-sized batch:
python -m survival_foundation_model.simulator.staged_xet --output "$OUT" --max-batches 1 --execute
# To continue the same remote dataset, omit --max-batches:
python -m survival_foundation_model.simulator.staged_xet --output "$OUT" --execute
```

Keep the study count, seed, shard size and generator environment identical on restart. A different-sized test corpus must not use this production destination. The runner appends deterministic shards and an inventory in the same commit, verifies Xet storage and each new shard's SHA-256 before deleting its staged copy, and marks completion in a separate commit after verification. It never deletes a Hub shard. Interrupted uploads leave local files available; a commit that succeeded before a lost response is discovered remotely on restart. Use one writer for this repository. The expected corpus size is about 19 GB; verify unused private storage before executing. The dry run makes no network calls.

For the hybrid production recipe, add `--workers 12 --batch-shards 13 --cuda-every 13`
to both the first batch and resume commands. CPU workers are single-threaded. A separate
CUDA worker handles shard indices divisible by 13. The assignment and GPU model are
part of the manifest because changing devices changes the seeded random stream.
