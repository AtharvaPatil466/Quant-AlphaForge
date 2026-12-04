# Bootstrap seeding correction · 2026-12-04

`factor_study.py` seeded each factor's full-sample stationary bootstrap with `abs(hash((variant, factor)))`. It seeded the FF5+UMD residual bootstrap with `abs(hash((variant, factor, "alpha")))`. `capacity_study.py` seeded each volatility-regime bootstrap with `abs(hash(regime))`. Python salts string hashing per process, so these intervals changed on every run unless `PYTHONHASHSEED` was fixed. CI fixed it at 0. Each seed is now the first 64 bits of SHA-256 over a UTF-8 label (`research/_stats.py::bootstrap_seed`). The CI pin and the reproduction instruction to set it are removed. Python does not salt integer hashes, so the per-AUM capacity seeds were already stable; `int(aum) % 2**31` keeps their values. The TSMOM and pairs grids hash numeric tuples and are unchanged.

**Scope.** Only descriptive full-sample intervals change. The Phase 4, Phase 5 and Tier 2 gates use per-window bootstraps with seed 0, and their FF5+UMD alpha bootstraps also use seed 0. All gate Sharpes, intervals, DSRs and decisions in the [equity rerun](EQUITY_RERUN_2026-12-04.csv) are bit-identical before and after the change. All point estimates are bit-identical too.

**Verification.** `tests/test_bootstrap_seed_stability.py` runs the factor-study and capacity call sites in two interpreters with different hash salts and requires identical intervals. Restoring any of the three `hash()` seeds makes it fail. The real-data PIT factor study (residualized, staged FF5+UMD reference) was rerun in a fresh process with `PYTHONHASHSEED=987654`. It reproduced the stable-seed output bit for bit.

**Results.** The hash-seeded column is the corrected 2026-12-04 rerun under `PYTHONHASHSEED=0`. It differs from the stable-seed run only in the bootstrap draws. Endpoints moved by at most 0.087 Sharpe in the factor study (2,000 draws) and 0.111 in the capacity regimes (1,000 draws). That is the Monte Carlo error of the percentile endpoints. One interval changed its relation to zero. The sector-neutral Residual Reversal (5d) net interval was [−1.363, −0.003] and is now [−1.319, +0.027]. No gate uses it.

Sector-neutral variant (the Phase 4 headline variant):

| Factor | Interval | Sharpe | Hash-seeded 95% CI | Stable-seed 95% CI |
|---|---|---|---|---|
| Momentum (12-1) | net | +0.24 | [−0.67, +0.93] | [−0.65, +0.94] |
| Momentum (12-1) | FF5+UMD residual | +0.18 | [−0.96, +0.86] | [−0.95, +0.89] |
| Mean Reversion (5d) | net | +0.09 | [−0.66, +0.76] | [−0.65, +0.76] |
| Mean Reversion (5d) | FF5+UMD residual | +0.06 | [−0.72, +0.72] | [−0.71, +0.67] |
| Volume Surge | net | +0.28 | [−1.39, +1.03] | [−1.36, +1.00] |
| Volume Surge | FF5+UMD residual | +0.27 | [−1.49, +1.03] | [−1.47, +1.03] |
| RSI Divergence | net | −0.68 | [−1.55, +0.06] | [−1.55, +0.09] |
| RSI Divergence | FF5+UMD residual | −0.63 | [−1.48, +0.10] | [−1.50, +0.10] |
| Earnings Drift | net | −0.37 | [−1.22, +0.27] | [−1.20, +0.30] |
| Earnings Drift | FF5+UMD residual | −0.34 | [−1.19, +0.30] | [−1.17, +0.32] |
| Amihud Illiquidity | net | +1.16 | [+0.07, +1.98] | [+0.03, +1.96] |
| Amihud Illiquidity | FF5+UMD residual | +1.21 | [+0.20, +1.97] | [+0.17, +1.93] |
| Idiosyncratic Volatility | net | −1.39 | [−2.10, −0.52] | [−2.06, −0.51] |
| Idiosyncratic Volatility | FF5+UMD residual | −1.40 | [−2.12, −0.58] | [−2.11, −0.60] |
| Residual Reversal (5d) | net | −0.71 | [−1.36, −0.003] | [−1.32, +0.03] |
| Residual Reversal (5d) | FF5+UMD residual | −0.73 | [−1.39, −0.02] | [−1.37, −0.05] |
| Low Volatility | net | −1.38 | [−2.09, −0.57] | [−2.08, −0.53] |
| Low Volatility | FF5+UMD residual | −1.39 | [−2.11, −0.61] | [−2.08, −0.59] |

Capacity study, legacy 50-name momentum at $100M AUM. Point estimates are identical to the published 2026-07-31 run:

| Regime | Sharpe | Published 95% CI | Stable-seed 95% CI |
|---|---|---|---|
| Low vol | +0.83 | [−0.07, +1.81] | [−0.09, +1.81] |
| Mid vol | +0.30 | [−0.59, +1.27] | [−0.52, +1.16] |
| High vol | −0.32 | [−1.26, +0.72] | [−1.24, +0.67] |
| All | +0.14 | [−0.45, +0.76] | [−0.48, +0.76] |

The [raw-variant rows and published columns](EQUITY_RERUN_2026-12-04_BOOTSTRAP_SEEDS.csv) are in the CSV. The main checkout's full-sample factor artifact (2026-08-25) predates the December corrections and was not residualized. Its intervals differ for reasons other than seeding, and it has no residual intervals.

The pinned-input CI reference was regenerated in the same change. Of its 133 drifts, 102 are bootstrap fields. The other 31 do not use the changed seeds: the random long-short baseline (seeds 0–99) and the new `unpriced_held_asset_days` field. They come from the 2026-12-03 PIT-eligibility and MV-cost commits, which had left that reference stale.
