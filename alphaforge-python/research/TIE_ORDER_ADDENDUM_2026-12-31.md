# Quintile tie-order correction · 2026-12-31

`factor_study.py` cut quintiles with `Series.sort_values()` in `quintile_leg_targets` and in the per-quintile loop of `quintile_backtest_from_returns`. `capacity_study.py` and the event-driven `PanelStrategy` used the same pattern. The default sort is numpy's quicksort, which does not fix the order of tied scores. On macOS arm64 `np.zeros(50).argsort()` returns `[0, 27, 28, …]`. Linux x86 CI kept column order. Each call site now sorts with `kind="stable"`, so tied names keep column order on every platform (commit 1de7025, merged in 2fa65ca).

**Why.** The `headline-metrics-diff` CI job failed on every run since ea00d82 with 88 drift lines. All of them were in RSI Divergence or in the DSR fields that depend on it. `rsi14()` scored every name 0 on its first rows (corrected below), so RSI's first rebalance date was a tie across the whole cross-section and its first-month quintiles held different names on each platform. Package versions were not the cause. A macOS venv with CI's pinned set (Python 3.12, numpy 1.26.4, pandas 2.2.2, scipy 1.13.1) reproduced the old reference, not CI.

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

## RSI warm-up correction

`rsi14()` set `rs = 1` wherever `avg_loss > 0` was false. In an incomplete 14-change window `avg_loss` is NaN, so the window fell through to RSI 50 and a factor score of 0 instead of a missing score. Under the 2026-12-03 eligibility rule a factor needs the history in its formula, but `build_factor_panels` only masks on a current member close and current volume. RSI therefore ranked names that did not yet have 14 changes. RSI is now NaN wherever its window is incomplete. Every complete-window value is bit-identical. A complete window with no down day keeps RS = 1 (RSI 50, where textbook RSI is 100). That is the convention of `computeRSI` in `data.js` and of `compute_js`, and it is not changed. On the real panel it applies to 132 of 1,046,043 scored name-days.

**Reach.** The bug was not limited to the first month. The ranking panel is masked to index membership, so a window is incomplete at the panel start, for a name's first 14 member closes and for 14 closes after any missing close. On the real panel 9,367 eligible name-days had no complete window. Of these, 5,195 fall in the first 14 sessions, 2,841 in the first 14 member closes of 209 names and 1,331 after gaps or re-entries for 24 names. Every year from 2016 to 2025 has 300 to 600 such name-days outside the first 14 sessions. On 91 of the 120 old RSI rebalance dates at least one such name was ranked, 583 name-dates in all. After the first date, 68 of them were held in a sector-neutral leg, including 17 in OOS-A and 8 in OOS-B. In the raw variant the counts are 31, 9 and 4. Sector demeaning also counted the zeros in each sector mean.

**Calendar.** A quintile schedule starts at the factor's first scored date. RSI's first rebalance moves from 2016-01-04, when every name scored 0, to 2016-01-25, and every later RSI rebalance moves by 14 sessions. The other eight factors already start at their own first scored dates. A diagnostic run removed the unscorable names but kept the old calendar. It moved no gate Sharpe by more than 0.04. Most of the larger moves below come from the 14-session shift. At 63- and 126-day rebalancing it changes the RSI sleeve's training returns, and its MV weight rises from 0.04 to 0.22 (MV-63) and from 0.11 to 0.18 (MV-126). These sleeves are sensitive to rebalance phase. The reported values use the corrected code with its calendar. The shift also raises RSI's unpriced held asset-days from 129 to 382 (raw) and 162 to 426 (sector-neutral).

**Gates.** No gate decision changes. Phase 4 admits 0/9, Phase 5 0/4 and Tier 2 0/8 with no near misses. No per-window gate result passes before or after. Four gate conditions change without changing a decision. The RSI OOS-B interval and the ICW and ICW-flip OOS-B intervals now include zero, so Phase 4 records 7 interval failures instead of 6. MV-126-shrunk loses sign agreement. The highest gate DSR is MV-63-volcap OOS-B, which moves from 0.838 to 0.857 against the 0.95 threshold. Sharpes are FF5+UMD residual Sharpes, OOS-A / OOS-B. The `-ext` rows equal their base rows.

| Study | Strategy | Old Sharpe | New Sharpe | Old DSR | New DSR |
|---|---|---:|---:|---:|---:|
| Phase 4 | RSI Divergence | −1.78 / −1.18 | −1.45 / −0.88 | 0.000 / 0.000 | 0.000 / 0.000 |
| Phase 5 | EWE | −1.64 / −0.83 | −1.64 / −0.79 | 0.000 / 0.000 | 0.000 / 0.000 |
| Phase 5 | ICW | −0.76 / −1.12 | −0.79 / −1.11 | 0.000 / 0.000 | 0.000 / 0.000 |
| Phase 5 | MV | +0.28 / −0.12 | +0.23 / −0.13 | 0.006 / 0.001 | 0.005 / 0.001 |
| Phase 5 | ICW-flip | −0.76 / −1.12 | −0.79 / −1.11 | 0.000 / 0.000 | 0.000 / 0.000 |
| Tier 2 | MV-63 | −0.47 / +0.67 | −0.92 / +0.72 | 0.238 / 0.814 | 0.090 / 0.834 |
| Tier 2 | MV-126 | +0.22 / −0.14 | +0.29 / −0.76 | 0.601 / 0.403 | 0.645 / 0.132 |
| Tier 2 | MV-63-volcap | −0.40 / +0.74 | −0.86 / +0.79 | 0.269 / 0.838 | 0.106 / 0.857 |
| Tier 2 | MV-126-volcap | +0.26 / −0.11 | +0.32 / −0.73 | 0.622 / 0.419 | 0.660 / 0.142 |
| Tier 2 | MV-63-shrunk | −0.31 / +0.59 | −0.43 / +0.71 | 0.314 / 0.784 | 0.258 / 0.831 |
| Tier 2 | MV-126-shrunk | +0.39 / +0.04 | +0.48 / −0.13 | 0.691 / 0.504 | 0.739 / 0.411 |

The other eight Phase 4 factors keep their Sharpes and intervals; their DSRs fall by 2.5–4.9% because the candidate set changed. Full-sample RSI Divergence, 2016–2025:

| Variant | Series | Old Sharpe | New Sharpe | Old 95% CI | New 95% CI |
|---|---|---:|---:|---|---|
| raw | net | −0.94 | −1.04 | [−1.75, −0.20] | [−1.61, −0.49] |
| raw | FF5+UMD residual | −0.87 | −0.95 | [−1.65, −0.07] | [−1.48, −0.46] |
| sector-neutral | net | −0.68 | −0.80 | [−1.55, +0.08] | [−1.47, −0.13] |
| sector-neutral | FF5+UMD residual | −0.64 | −0.75 | [−1.51, +0.10] | [−1.41, −0.09] |

Full-sample SR0 rises from 1.280 to 1.294 (raw) and 1.271 to 1.282 (sector-neutral). The Amihud Illiquidity full-sample DSR falls from 0.416 to 0.398 (raw). Hansen SPA, White's Reality Check and the best factor are unchanged. All [changed rows at full precision](EQUITY_RERUN_2026-12-31_RSI_WARMUP.csv) are in the CSV. Its old columns are current main after the tie-order fix.

**Reproduction.** The runs used the commands in the [MV accounting addendum](MV_ACCOUNTING_ADDENDUM_2026-12-03.md), preceded by the TSMOM and pairs studies, on scratch copies of the quarantine store, PIT artifacts and the staged reference (SHA-256 `bad05694…`). Python 3.13.0, numpy 2.4.2, pandas 3.0.3, scipy 1.17.1. The TSMOM and pairs outputs matched the archived files exactly. `TestRsiWarmup` in `tests/test_factor_study_helpers.py` fails on the old `rsi14()`. The pinned-input CI reference was regenerated in the CI-matched venv. On that synthetic panel the RSI rows and every DSR change, and the CI diff passes in both environments.
