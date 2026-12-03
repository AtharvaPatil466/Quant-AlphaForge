# December 3, 2026 addendum to the Tier 1 equity gate

This retrospective calibration supersedes the interpretation of the June “0 of 96” comparison for equity. The May decisions and their three locked conditions are preserved. The DSR alternatives below measure sensitivity and carry no promotion authority. The IC statistic reported over five contiguous groups of dates fits no model and uses only the test indices. Its training-sample purge and embargo cannot affect the reported IC. The statistic is descriptive and has never contributed to the verdict. **Passing difficulty is unchanged.**

## Historical trial families

The frozen gate evaluated nine sector-neutral factors and four combinations across two windows. Phase 4 estimated the variance of trial Sharpes from 18 full-history panel Sharpes (raw-score and sector-neutral variants, with FF5+UMD residual Sharpes available for the headline run) plus two best raw grid Sharpes. The winners were +0.567 from 15 TSMOM configurations and −3.486 from three pairs configurations. Phase 5 appended four raw full-period combination Sharpes, including days used for fitting and both OOS windows, bringing the declared count to 24. Repeated ICW/ICW-flip values remain in the family. These observations differ in selection, return basis, and sample. The 24 is the historical declared count. It need not equal the effective number of independent tests.

We archived the gate's original candidate arrays, window statistics and hashes of the source reports. The local factor-study JSON can be regenerated or overwritten independently of the gate. Reading the gate artifact itself avoids accidentally reconstructing its reference distribution from a later run. For each May comparison use the reported Gaussian moment assumption, annualization 252, and the original window size. The artifact records summary statistics and lacks daily residual paths, so this historical comparison cannot estimate tail moments from them.

| Deflation method applied to historical MV-21 | Reference SD in annual Sharpe units | OOS-A DSR | OOS-B DSR | Both DSR checks |
|---|---:|---:|---:|---|
| Historical mixed empirical family, reproduced by canonical `from_trials` | 1.039 | 0.9196 | 0.7009 | Fail |
| Canonical count-only DSR, N=24 | Analytic | 0.9891 | 0.9237 | Fail |
| Dispersion of the 18 factor alpha estimates, N held at 24 | 0.437 | 0.9989 | 0.9860 | Pass |
| Dispersion of factor alphas plus TSMOM/pairs maxima, N held at 24 | 0.806 | 0.9796 | 0.8797 | Fail |
| Dispersion of window-matched alpha Sharpes, N held at 24 | Per window | 0.7514 | 0.6957 | Fail |

The same-window comparison uses all 13 evaluated alpha series available for Phase 5 (nine in Phase 4). These incomplete proxy families isolate sensitivity to dispersion at the same N. Using them to select a favorable estimator after reading MV's results would invalidate a confirmatory decision. The historical MV returns also contain the signed-cost error documented in the December portfolio correction.

The historical gate and the canonical empirical implementation agree to less than 1e−8 across all 26 strategy-window rows. The count-only implementation flips one OOS window and zero two-window outcomes. Holding N at its declared value and using the 18-panel dispersion flips both MV windows and one overall historical outcome. Repeating the original 96 grid configurations with the analytic count-only versus empirical estimators produces **5, 11, and 13 threshold disagreements** for the three fixed dispersions 0.437, 0.806, and 1.039 respectively. This counterfactual holds each measured SD fixed and varies N on the published grid. These 96 scenarios are synthetic sensitivity points. The empirical comparison and its 26 real strategy-window rows answer different questions.

## December corrected portfolios

Using the corrected cost and membership paths, the canonical count-only estimator uses the sample standard deviation, skewness and excess kurtosis measured on each window’s daily FF5+UMD residual-plus-alpha returns. The legacy estimator uses the population standard deviation for observed Sharpe. Both use 24 declared trials. All four combinations fail under both estimators.

| Strategy | Rerun legacy estimator A / B | Canonical observed-moment DSR A / B |
|---|---:|---:|
| EWE | 0.000000 / 0.000022 | 0.000008 / 0.000805 |
| ICW | 0.000033 / 0.000003 | 0.001152 / 0.000155 |
| MV | 0.005839 / 0.001009 | 0.057002 / 0.016091 |
| ICW-flip | 0.000033 / 0.000003 | 0.001152 / 0.000155 |

[Corrected window moments and source hashes](equity_2026_12_gate_moments.json)

## Power for the equity configuration

The simulation resamples 8,383 demeaned daily SPY log returns in circular stationary blocks of mean length 21. Each of 600 simulations uses two independently drawn paths of 501 and 502 days. Add a drift for each target Sharpe and evaluate DSR >0.95, a positive 95% stationary-bootstrap Sharpe interval, and positive sign in **both** paths. We use 300 bootstrap resamples within each simulated window (the historical study used 2,000). The common draws across drift values support interpolation. The count-only estimator uses observed skew and excess kurtosis. The historical estimator uses its original Gaussian assumption and fixes the archived family dispersion, hence its power is conditional on that dispersion. This experiment measures detectability at the return-series stage and does not model factor construction, execution or uncertainty from estimating the full family again.

| Two-window gate with 24 declared trials | MDE at 50% power | MDE at 80% power | Power at true SR 1 | Power at true SR 2 |
|---|---:|---:|---:|---:|
| Canonical DSR | 3.04 | **4.04** | 0/600 | 8.7% |
| Historical mixed-family DSR | 3.56 | **4.63** | 0/600 | 1.2% |

At 80% power the binomial Monte Carlo standard error is approximately 1.6 percentage points. Grid interpolation and the SPY noise assumption introduce further uncertainty. The previously quoted 2.40 belongs to the VIX-like 28-trial, two-five-year-window calibration. Failure to detect a premium under these configurations leaves smaller effects unresolved.

## Ken French positive controls

We downloaded the daily US five factors and momentum series directly from the Ken French Data Library, September 2026 CRSP vintage. Returns are daily excess-market or spread returns in decimal units. We used all six factors, a common complete-year range and no tuning of signs. For the calendar-matched test we used all French trading days within each actual equity OOS window. For the long-history check we split the common complete history from 1964 through 2025 into consecutive 31-year halves. Each factor enters as a standalone premium. Regressing a positive control on itself would erase the quantity under test. The controls test statistical detection on published factor returns, before trading frictions.

| Premium | SR 2022–23 / 2024–25 | Canonical DSR A / B | SR 1964–94 / 1995–2025 | Canonical DSR A / B |
|---|---:|---:|---:|---:|
| Market minus risk-free | −0.01 / 0.97 | 0.023 / 0.276 | 0.33 / 0.53 | 0.438 / 0.830 |
| SMB | −0.21 / −0.74 | 0.011 / 0.001 | 0.39 / 0.04 | 0.551 / 0.038 |
| HML | 0.50 / −0.01 | 0.101 / 0.023 | 0.90 / 0.16 | 0.999 / 0.134 |
| RMW | 0.49 / −0.42 | 0.099 / 0.005 | 0.64 / 0.49 | 0.948 / 0.769 |
| CMA | 0.36 / −0.84 | 0.070 / 0.001 | 0.87 / 0.25 | 0.998 / 0.283 |
| Momentum | 0.11 / 0.87 | 0.034 / 0.220 | 1.20 / 0.31 | 1.000 / 0.400 |

**The gate passed none of the six positive controls** on the two equity windows and none on the two long-history halves. This holds for the canonical count-only test using observed window moments and the archived mixed-family benchmark with its Gaussian assumption. Several premia clear the long first half individually. Each misses at least one required condition across the pair. These are specific realized paths. The failed positive controls do not establish that these premia have zero expected returns.

## Reproduction

From the repository root, download the archives to a scratch directory. The French library revises its series. Compare the SHA-256 hashes in the output to establish the vintage; the legacy equity inputs are the archived May values. To replay in a different installation supply the original SPY adjusted-close parquet as the third argument. The script writes all per-window estimates, confidence intervals, source hashes and power curves.

```sh
curl -fLO https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip
curl -fLO https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_daily_CSV.zip
python alphaforge-gauntlet/reports/equity_calibration.py F-F_Research_Data_5_Factors_2x3_daily_CSV.zip F-F_Momentum_Factor_daily_CSV.zip alphaforge-vix/data/etps/spy.parquet
```

[Ken French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) · [Machine-readable results](out/equity_calibration_2026-12-03.json) · [May gate inputs](equity_2026_05_gate_inputs.json)
