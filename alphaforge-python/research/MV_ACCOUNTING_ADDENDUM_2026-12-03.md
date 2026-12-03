# MV transaction cost correction and addendum · 2026-12-03

Effective for corrected equity reruns. This addendum supersedes the use of signed, after-cost factor return streams in Phase 5 §4.3 and the eight Tier 2 variants. The historical designs and verdicts remain available. Reuse of the 2022–2025 outcomes makes this a retrospective correction.

## Portfolio accounting

For each factor, form the original long and short quintiles at its scheduled dates. Fit the training-window mean and covariance to their gross returns. Freeze the mix, multiply each sleeve’s signed stock targets by its coefficient, and sum by stock. Today’s targets earn the next trading day’s return. At each rebalance, turnover is the sum of the absolute changes in combined stock targets. Deduct `0.0003 × turnover + 0.001 × turnover²` from the portfolio on that date, including the opening trade. The vol-target variants apply their frozen training scalar to target positions before impact. EWE, ICW, and ICW-flip already form a single score-level book and charge its trades.

The change removes the cost credit received by short sleeves and can reduce costs when sleeves cross. The net effect on passing depends on the weights. The trial list, windows and numeric pass thresholds stay fixed. All results retain the original panel convention of computing returns at daily target weights and charging target changes. Weight drift, extra trading to maintain those weights, realized slippage and liquidation proceeds for unpriced delistings can change executable performance. The historical 2016-start panel also makes the two extended-history rows duplicates. These rows provide no evidence about training from 2010. The legacy ICW labels for the final 21 training dates used observations beyond the weight freeze. In the final rerun, forward labels are computed after cutting returns off at 2021-12-31. This removes OOS leakage. The direction of its effect on passing depends on the realized returns.

## Zero-alpha controls

With seed 42, five independent random score panels and independent daily stock noise (50 stocks, 2,520 business days, 1.2% daily standard deviation), the original code fitted net sleeves on the configured training window. Statistics below use observations from 2022 onward.

| Rebalance (days) | Legacy signed net | Same mix, gross | Sharpe uplift from credit | Correct gross fit, charged net |
|---:|---:|---:|---:|---:|
| 21 | +2.252 | −0.073 | +2.325 | −1.398 |
| 63 | +0.767 | +0.004 | +0.763 | +0.185 |
| 126 | +1.053 | +0.849 | +0.204 | +0.448 |

The accounting uplift shrinks with the rebalance frequency. Random gross returns make the three realized legacy Sharpes non-monotonic. A separate zero-mean fixed spread with 2,000 alternating ±1% daily outcomes yields a net Sharpe within 0.005 of zero after its entry cost. A pair of offsetting sleeves has exactly zero costs and P&L. Persistent turnover on a zero-alpha process has negative expected net returns. These controls are in `tests/test_mv_cost_accounting.py`.

## Equity reruns

Each cell gives OOS-A (2022–23) / OOS-B (2024–25). Sharpe refers to the FF5+UMD regression intercept plus residuals. DSR uses the as-implemented gate for continuity. The calibration addendum separately assesses the effect of mixing trial types. The middle column isolates accounting on the original 476-stock data loader. The final run also includes the corrected point-in-time loader (661 priced stock columns) and the causal ICW label cutoff.

| Strategy | Published Sharpe | Accounting correction, old loader | Final Sharpe | Published DSR | Final DSR |
|---|---:|---:|---:|---:|---:|
| EWE | -1.71 / -0.94 | -1.88 / -0.80 | -1.64 / -0.83 | 0.000 / 0.000 | 0.000 / 0.000 |
| ICW | -0.60 / -1.00 | -0.59 / -1.15 | -0.76 / -1.12 | 0.000 / 0.000 | 0.000 / 0.000 |
| MV | +3.06 / +2.43 | -1.25 / -0.27 | +0.28 / -0.12 | 0.920 / 0.701 | 0.006 / 0.001 |
| ICW-flip | -0.60 / -1.00 | -0.59 / -1.15 | -0.76 / -1.12 | 0.000 / 0.000 | 0.000 / 0.000 |
| MV-63 | +0.79 / +1.97 | -0.27 / +0.29 | -0.47 / +0.67 | 0.726 / 0.988 | 0.238 / 0.814 |
| MV-126 | +0.95 / +0.11 | -0.14 / -0.26 | +0.22 / -0.14 | 0.793 / 0.360 | 0.601 / 0.403 |
| MV-63-volcap | +0.79 / +1.97 | -0.75 / -0.20 | -0.40 / +0.74 | 0.726 / 0.988 | 0.269 / 0.838 |
| MV-126-volcap | +0.95 / +0.11 | -0.36 / -0.53 | +0.26 / -0.11 | 0.793 / 0.360 | 0.622 / 0.419 |
| MV-63-shrunk | +0.62 / +1.85 | -0.29 / +0.54 | -0.31 / +0.59 | 0.641 / 0.982 | 0.314 / 0.784 |
| MV-126-shrunk | +0.87 / -0.31 | +0.17 / -0.46 | +0.39 / +0.04 | 0.759 / 0.172 | 0.691 / 0.504 |
| MV-63-ext | +0.79 / +1.97 | -0.27 / +0.29 | -0.47 / +0.67 | 0.726 / 0.988 | 0.238 / 0.814 |
| MV-126-ext | +0.95 / +0.11 | -0.14 / -0.26 | +0.22 / -0.14 | 0.793 / 0.360 | 0.601 / 0.403 |

Direct replay of the unmodified Phase 5 program against this checkout’s parquet store and reference CSV yielded annualized FF5-adjusted OOS Sharpes of EWE -1.88 / -0.80, ICW -0.59 / -1.15, MV +3.28 / +2.46, ICW-flip -0.59 / -1.15. The saved May numbers came from an earlier run. The original input/dependency snapshot could not be identified exactly.

Keeping the replay’s MV coefficients frozen, gross OOS Sharpes were −0.04 / −0.91. Charging turnover on the combined stock trades gave −1.09 / −1.95. Fitting on gross inputs as well gave −1.25 / −0.27 on the same old universe. The controlled comparison isolates the sign bug from the membership correction.

The corrected Phase 5 gate returns 0/4 and the Tier 2 gate returns 0/8 with zero near misses. The six distinct as-run Tier 2 full-period Sharpes reflect the effect of position scaling on quadratic impact. Four distinct full-period Sharpes fed the historical gate. Neither outcome supports the old interpretation of a short-horizon tradable MV signal.

## Reproduction

From `alphaforge-python`, use the local quarantine history, PIT artifacts and `research/out/phase3_reference_staged.csv`. The staged reference input has SHA-256 `bad0569443adc88cf09abd55412af8f836ec44e2deba711fc22b9278de7d3d28`. The paired inputs span 2,514 market sessions. Use the configured bootstrap count (2,000 Tier 1, 4,000 Tier 2) and block size of 21.

```sh
export ALPHAFORGE_FACTOR_STUDY_RESIDUALIZE=1
export ALPHAFORGE_REFERENCE_FACTORS=research/out/phase3_reference_staged.csv
python research/factor_study.py
python research/phase4_gate.py
python research/phase5_combine.py
python research/phase5_gate.py
python research/tier2_gauntlet.py
python research/tier2_gate.py
python -m pytest tests/test_mv_cost_accounting.py
```

Run these commands individually. An evaluated gate can return nonzero when zero strategies survive. Preserve prior output snapshots before rebuilding the fixed output paths. Phase 4/5 mixed-family gates also read the archived TSMOM and pairs grid inputs.
