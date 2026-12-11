# Implementation handoff: a survival-task simulator for in-context learning

## Objective and scope

Build a reproducible stream of different survival studies, not a warehouse of rows from one distribution. Use the [TabFM-style study design](../STUDY_DESIGN.md): pretrain on synthetic context/query episodes, freeze the weights, and evaluate on independent real cohorts. This plan covers the simulator through its training interface; the scientific benchmark is downstream. Do not modify either cancer manuscript, its results, or the existing evaluator. Do not start bulk generation, paid jobs or model training as part of this handoff.

Version 1: baseline predictors, one event type, elapsed time from a common origin per patient, right censoring. Calendar recruitment can shorten follow-up but is **not** left truncation. Competing events, interval censoring, treatments as interventions and longitudinal predictors are out of scope.

## Core already implemented

Read [core.py](core.py) and run the tests in [readme.md](readme.md) first. No method below claims to reconstruct Google's proprietary training run. The APIs accept float32/float64 tensors on one device. Leading dimensions follow PyTorch broadcasting; for example, use rates of shape `[studies, patients, K]`, thresholds `[studies, patients]`, and shared cuts `[K-1]`. A per-study scalar parameter needs shape `[studies, 1]`. Group studies by compatible cut grid, or call per grid. Use bounded parameters and reject nonfinite generated outputs with the replay seed; extreme inputs can overflow even when all parameters are finite.

| Operation | Law / contract |
|---|---|
| Draw latent event | Draw one independent exponential threshold E with unit rate per patient. Given covariates x and a study's parameters, solve H(T given x) = E. Then S(t given x) = exp(-H(t given x)). Supply E explicitly; do not generate new thresholds inside the clock functions. |
| Weibull PH | H(t) = (t/s)^k exp(eta), with scale s > 0, shape k > 0, log relative hazard eta = f(x). Invert as T = s [E exp(-eta)]^(1/k). Larger eta means earlier events at the same E. |
| Piecewise exponential | Use cuts 0 = b0 < b1 < ... and a last interval extending to infinity. Interval j has positive rate r_j(x). Accumulate rate times exposure. In the first interval containing the threshold, T = b_j + (E - H(b_j))/r_j. Rates can change order by interval; the **survival curves** cross only if cumulative hazards change order. |
| Log-normal AFT | Draw Z from the standard normal and set log(T) = mu(x) + sigma Z, with sigma > 0. The conditional median is exp(mu(x)); shifting mu rescales all quantiles. |
| Observe | Set Y = min(T,C), delta = 1[T <= C]. Exact ties count as events. Compute this before any display rounding. The core accepts finite nonnegative durations; for an admin-only study pass the actual cutoff, not infinity. |

### A. Define a replayable study

**Write:** `config.py` (validated versioned settings), `seeds.py`, and `episode.py` (typed containers). Give every study a stable ID. Derive named RNG streams from root seed, split namespace, study ID and component name using a stable hash or seed sequence, never process-randomized Python `hash()`. Separate streams for graph, predictors, risk parameters, event draws, dropout draws, recruitment and row split. Record version, backend, dtype and upstream prior revision. Replay is required within a pinned environment, not bitwise across CPU and GPU RNG implementations.

**Outputs:** (1) model inputs: context X/Y/delta, query X, masks and feature types; (2) training targets: observed query Y/delta only; (3) diagnostic truth: latent times, curve evaluator and simulator parameters. The model's forward call must accept (1) only. Keep (3) optional and out of ordinary training batches. Oracle curves conditional on fully observed X must not be labeled as conditional on the observed columns if an informative predictor has been masked.

**Pass when:** same ID/config/device reconstructs the study across worker counts and iteration order; split namespaces do not reuse studies; changing the dropout seed leaves X and T identical. Altering or deleting query outcomes and diagnostic truth must leave the serialized model inputs identical.

### B. Generate predictors and risk

**Write:** `covariates.py` with two adapters returning X and feature types, and `risk.py` returning one risk value per patient or per patient and interval. First implement a small correlated Gaussian/block generator with categorical thresholding, nuisance and redundant columns. Next wrap the [TabICL graph-based prior](https://github.com/soda-inria/tabicl), recording commit, licence and config. Discard upstream classification/regression targets; never let them become hidden predictors. Independently draw a study-specific subset of informative variables and weak, moderate or null effects. Introduce nonlinearities and interactions only after testing the linear case.

**Pilot settings, not empirical estimates:** 64-512 patients and 4-32 predictors per study; start with complete predictors. Add missing predictors in a separate configuration. Under the main conditionally independent censoring scenario, keep any common driver of event risk and dropout observed. Generate mechanism parameters from explicit bounded ranges saved in the config, not from statistics of the query rows.

**Pass when:** shapes, categorical codes, correlations, nuisance columns and informative-column counts match the requested configuration; null effects give identical conditional curves for different x; changing the row split cannot change the generated study.

### C. Combine event and follow-up generators

**Write:** `clocks.py` as the stochastic adapter around the deterministic core. Start with two event families crossed with two observation mechanisms; save the realized event count, not just an intended censoring fraction.

| Initial mechanism | Implementation | Independent fixture |
|---|---|---|
| Weibull PH | Sample s, k and f(x); call `weibull_time`. Include k = 1 as a constant-hazard case. | For s = 2, k = 1, eta = 0, S(2) = exp(-1). |
| Piecewise hazards | Construct positive interval rates from bounded log rates and interval-specific covariate effects. | Two groups: rates [2, 0.25] versus [1, 1] with cut at 1. Their cumulative hazards are equal at t = 7/3, and survival order reverses there. |
| Administrative closure | Draw entry A before study closure D, both in calendar units. Set duration C = D - A. | Late entrants have shorter potential follow-up; no observed duration exceeds D - A. |
| Closure plus dropout | Draw a separate Exp(1) threshold and divide by a positive dropout rate depending on measured x; C = min(D - A, dropout duration). | At fixed x, event and dropout thresholds use independent draws. Raising the dropout rate on the same patients cannot increase the number of observed events. |

Choose predictor family, event family and follow-up mechanism separately. Do not enforce a censoring percentage by deleting rows after seeing their outcomes. If targeting a distribution of event counts, tune parameters on separate pilot draws, then freeze them. Log sparse and zero-event contexts rather than silently redrawing them. Log-normal AFT is implemented and included in smoke tests; being smoke-tested does not make it a training family. Before pretraining, explicitly reserve at least one entire mechanism family for evaluation, not just different random seeds.

### D. Check correctness before calling anything realistic

**Write:** `validation.py`, independent reference fixtures and tests. Retain the existing fixed-seed fast suite. Add broadcasting/property tests, time-unit rescaling, no-signal, crossing curves, changed-follow-up/same-risk and changed-risk/same-follow-up examples. Check S(0) = 1, monotonicity, finite positive sampled times and round trips H(T) = E. Test query-horizon grids by explicitly introducing a horizon axis. Use float64 on CPU as the numerical reference and shared explicit thresholds for float32 CUDA comparisons.

**Independent check:** compare simulated event quantiles and survival at prespecified horizons against [simsurv](https://www.jstatsoft.org/article/view/v097i03) under identical hazards. Compare distributions, not patient-by-patient draws across RNGs. For uncensored fixtures compare empirical survival to the analytic value with a tolerance set in advance using binomial Monte Carlo error. Under independent censoring compare Kaplan-Meier on observed outcomes with known marginal survival (average the individual curves); do not apply this marginal check uncritically under covariate-dependent censoring. Pin reference package versions and record parameters, seeds, sample size and tolerances. An unavailable R package is a skipped independent check, not a passing one.

### E. Audit realism without tuning to the final benchmark

**Write:** `profiles.py` plus a small report comparing the distribution **across studies** of observable characteristics. Assign real datasets to development or sealed final evaluation by source/cohort before inspecting profiles; disallow duplicate patients or repackaged cohorts across that boundary. Use only approved development summaries to inform parameter ranges and record that use. Do not copy patient rows into pretraining.

Compare cohort sizes, number of events, censoring fraction, time quantiles, reverse Kaplan-Meier follow-up, numbers at risk, survival at supported horizons, missingness and feature dependence. Where compatible strata exist, compare subgroup curves, not just overall curves. Two cohorts can have the same event fraction and radically different follow-up. Document where synthetic tasks do not cover the development cohorts and which stress scenarios intentionally extend beyond them. Matching a marginal curve is not evidence of clinical validity.

### F. Stream, profile and hand off

**Write:** `stream.py` (iterable study batches), `bench.py` (CPU versus GPU), and `smoke.py` (single command, explicit seed and device). Avoid storing millions of datasets. Save a versioned config, a handful of replay IDs and a summary; enable diagnostic truth only when requested. Bound queued batches, group by table shape where useful, and keep the default smoke run short and CPU-compatible.

**Benchmark protocol:** feed the same distribution of study sizes to vectorized CPU, CPU generation plus device transfer, and GPU generation. Warm up, synchronize CUDA on timed boundaries, include allocation/transfer in end-to-end timing, and record studies/s, patients/s, observed events/s, peak device memory, CPU threads and hardware. Validation checks in the reference kernels can synchronize CUDA; profile before considering a separately tested fast path. A 4 GiB laptop GPU is a pilot target, not an assumed speedup. Keep local smoke tests within 12 CPU cores and 12 GB host RAM; do not launch long or cloud jobs without approval.

**Integration test:** feed a batch through a minimal model-input consumer and separate censored likelihood. The query loss for one row is H(Y) - delta log h(Y); a censored row supplies survival up to Y, not a fabricated event. Fit any time or feature normalization on context only. Compare a query scored alone versus in a reordered batch and check padding does not affect outputs once the actual backbone exists.

## Handoff and scale decision

1. Deliver A-C with deterministic smoke episodes and tests; no backbone required.
2. Deliver D-E with independent checks, documented skips and a development-cohort coverage report. Validate on simulation truth and real summaries separately.
3. Deliver F with one runnable smoke command and measured end-to-end timings. Preserve a small, held-out replay suite for future regressions.
4. Only after approval, start a small TabFM-style pretraining pilot: cross simple/diverse covariates with simple/diverse event laws, match budgets and keep censoring coverage comparable. Use validation studies for model choice, never the final real-data suite. Return to the [parent design](../STUDY_DESIGN.md) for model baselines, calibration and supported-horizon integrated Brier score.

## Reference map

- [Bender, Augustin and Blettner (2005)](https://doi.org/10.1002/sim.2059): inverse cumulative hazard for proportional hazards.
- [Crowther and Lambert (2013)](https://doi.org/10.1002/sim.5823): flexible event laws and time-dependent effects.
- [Brilleman et al. (2021)](https://doi.org/10.18637/jss.v097.i03): independent simulation reference.
- [Smith, Lambert and Rutherford (2022)](https://doi.org/10.1186/s12874-022-01654-1): comparing synthetic and real covariates and survival patterns.
- [SurvivalPFN prior and training code](https://github.com/rgklab/SurvivalPFN): existing survival-specific comparator, not evidence for our implementation.
