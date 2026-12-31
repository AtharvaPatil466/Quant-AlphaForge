# Quintile tie-order correction · 2026-12-31

`factor_study.py` cut quintiles with `Series.sort_values()` in `quintile_leg_targets` and in the per-quintile loop of `quintile_backtest_from_returns`. `capacity_study.py` and the event-driven `PanelStrategy` used the same pattern. The default sort is numpy's quicksort, which does not fix the order of tied scores. On macOS arm64 `np.zeros(50).argsort()` returns `[0, 27, 28, …]`. Linux x86 CI kept column order. Each call site now sorts with `kind="stable"`, so tied names keep column order on every platform (commit 1de7025, merged in 2fa65ca).

**Why.** The `headline-metrics-diff` CI job failed on every run since ea00d82 with 88 drift lines. All of them were in RSI Divergence or in the DSR fields that depend on it. `rsi14()` scored every name 0 on its first rows, so RSI's first rebalance date was a tie across the whole cross-section and its first-month quintiles held different names on each platform. Package versions were not the cause. A macOS venv with CI's pinned set (Python 3.12, numpy 1.26.4, pandas 2.2.2, scipy 1.13.1) reproduced the old reference, not CI.

**Scope.** On the real PIT panel the change alters RSI's daily returns from 2016-01-06 to 2016-02-03 only, the first holding month. Other ties come from stale prices that give equal 5- or 10-day returns. They sit in the middle quintiles of Mean Reversion (5d) and Earnings Drift and move those quintiles' annualized returns by at most 0.06 percentage points. The full-sample RSI rows change. Because SR0 uses the variance of Sharpe across trials, every factor's full-sample DSR moves in the third or fourth significant figure. The Phase 4 and Phase 5 gate candidate sets include the full-sample RSI FF5+UMD residual Sharpes, so every Phase 4 and Phase 5 gate DSR also moves, by at most 0.13% of its value. The following are bit-identical before and after: every per-window gate Sharpe and bootstrap interval in Phase 4, Phase 5 and Tier 2, all Tier 2 DSRs, the Phase 5 combination and Tier 2 result files, Hansen SPA, White's Reality Check, the cross-validated IC, the baselines, the best factor and the capacity study. The gates still admit 0/9 factors, 0/4 combinations and 0/8 slower variants with no near misses.

**Verification.** The pinned-input reference was regenerated in that CI-matched venv with the stable sort. The factor-study artifact uploaded by failing CI run 52322864683 (Linux, before the fix) is within the CI tolerance of it, with 0 drift lines. Against the previous macOS reference the same artifact has 88. `TestQuintileTies` in `tests/test_factor_study_helpers.py` ranks a 50-way tie and requires column order in both legs. CI run 52925637720 on 2fa65ca passed every job, including `headline-metrics-diff`. For the real-data comparison, the PIT factor study (residualized, staged FF5+UMD reference), Phase 4, Phase 5 and Tier 2 were rerun at 720a429 (before) and 9cc5e41 (after) from scratch copies of the parquet store and PIT artifacts. The before run reproduced all 42 gate rows of the [equity rerun](EQUITY_RERUN_2026-12-04.csv) and all 36 factor-study rows of the [seed comparison](EQUITY_RERUN_2026-12-04_BOOTSTRAP_SEEDS.csv) bit for bit. The capacity study output was identical in both runs.

**Results.** Full-sample RSI Divergence, 2016–2025:

| Variant | Series | Sharpe before | Sharpe after | 95% CI before | 95% CI after |
|---|---|---:|---:|---|---|
| raw | net | −0.9378 | −0.9399 | [−1.7518, −0.1982] | [−1.7527, −0.2005] |
| raw | FF5+UMD residual | −0.8660 | −0.8686 | [−1.6433, −0.0664] | [−1.6479, −0.0723] |
| sector-neutral | net | −0.6757 | −0.6780 | [−1.5472, +0.0861] | [−1.5530, +0.0832] |
| sector-neutral | FF5+UMD residual | −0.6324 | −0.6353 | [−1.4961, +0.1027] | [−1.5054, +0.1007] |

Derived figures:

| Figure | Before | After |
|---|---:|---:|
| Full-sample DSR SR0, raw | 1.27948 | 1.27976 |
| Full-sample DSR SR0, sector-neutral | 1.27045 | 1.27065 |
| Amihud Illiquidity full-sample DSR, raw | 0.4161 | 0.4158 |
| Amihud Illiquidity full-sample DSR, sector-neutral | 0.3669 | 0.3667 |
| RSI sector-neutral training-window Sharpe (2016–2023) | −0.6472 | −0.6499 |
| Phase 4 Amihud Illiquidity gate DSR, OOS-A / OOS-B | 0.004426 / 0.000120 | 0.004423 / 0.000120 |
| Phase 5 MV gate DSR, OOS-A / OOS-B | 0.005839 / 0.001009 | 0.005835 / 0.001008 |

The dated CSVs `EQUITY_RERUN_2026-12-04.csv` and `EQUITY_RERUN_2026-12-04_BOOTSTRAP_SEEDS.csv` keep the pre-fix values. They record the 2026-12-04 runs as produced.
