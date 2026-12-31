# AlphaForge equity research verdict

## Correction issued 2026-12-03

The historical May decision was **CLOSED FAILED**. The corrected rerun again admits zero strategies. The earlier explanation that lower turnover destroyed a genuine monthly alpha is withdrawn. Shorting after-cost factor sleeves credited the overlay with their transaction costs. Fitting on gross returns and charging the combined stock trades removes this credit. [Fix and all twelve strategy comparisons](alphaforge-python/research/MV_ACCOUNTING_ADDENDUM_2026-12-03.md)

| Portfolio | Published FF5-adjusted Sharpe A / B | Corrected Sharpe A / B |
|---|---:|---:|
| Monthly MV | +3.06 / +2.43 | +0.23 / −0.13 |
| Quarterly MV | +0.79 / +1.97 | −0.92 / +0.72 |
| Semiannual MV | +0.95 / +0.11 | +0.29 / −0.76 |

The corrected column includes the 2026-12-31 RSI warm-up fix. Before it the three rows were +0.28 / −0.12, −0.47 / +0.67 and +0.22 / −0.14. No gate decision changed. [RSI warm-up correction](alphaforge-python/research/TIE_ORDER_ADDENDUM_2026-12-31.md)

The study ranks observed index members using information available on the ranking date. Prices from outside membership can mark a position held through a removal. Missing terminal proceeds remain an important bias. The revised panel has 661 priced names and 2,514 sessions. Ranks and stock returns use observed inputs. At evaluation time a portfolio regression on FF5 plus momentum supplies the alpha-adjusted return series. [PIT correction and factor-by-factor results](alphaforge-python/research/EQUITY_DATA_ADDENDUM_2026-12-03.md)

## 3. Signals & Combinations Evaluated

We tested **9 cross-sectional factors** and **4 portfolio-level combination strategies**.

### 3.1 Base Factors
1. **Momentum (12-1)**: Trailing 12-month return excluding the most recent month.
2. **Mean Reversion (5d)**: Inverse of 5-day return.
3. **Volume Surge**: Short-term vs long-term volume moving average.
4. **RSI Divergence**: Standard 14-day RSI minus 50.
5. **Earnings Drift**: 10-day return proxy.
6. **Low Volatility**: Inverse realized 60-day volatility.
7. **Amihud Illiquidity**: Absolute return divided by dollar volume.
8. **Idiosyncratic Volatility**: Residual volatility against an EW market proxy.
9. **Residual Reversal (5d)**: 5-day mean reversion residualized against the market.

### 3.2 Combinations (Phase 5)
1. **EWE**: Equal-Weight Ensemble of all 9 factors.
2. **ICW**: IC-Weighted Ensemble.
3. **ICW-flip**: Sign-corrected IC-Weighted Ensemble.
4. **MV**: Markowitz Mean-Variance overlay with covariance-aware weights frozen on the training window.

---

## Decision and interpretation

The gate requires DSR above 0.95, a stationary-bootstrap 95% Sharpe interval excluding zero in each window, and matching signs across windows. A and B cover 2022–23 and 2024–25. The corrected cost is 0.0003 times turnover plus 0.001 times turnover squared. The observed end-to-end result was 0/9 single factors, 0/4 combinations and 0/8 Tier 2 variants. Time-block IC summaries describe variation across dates and do not fit or evaluate an estimator on a purged training set.

Under the equity configuration with 24 trials and 501/502 sessions, the estimated 80%-power annualized Sharpe is 4.04 for the canonical count-based gate and 4.63 conditional on the historical mixed trial dispersion. None of six Ken French positive controls passed both windows, including when evaluated across two 31-year halves. The equity gate gives insufficient evidence to promote a strategy and leaves plausible smaller effects unresolved. [Calibration and positive controls](alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md)


## Verification on 2026-12-04

A fresh run starting at the raw Phase 3 reference and characteristics files reproduced the correction from local prices and archived PIT membership. The raw-return single-factor sensitivity also admitted 0/9. The legacy 50-name momentum and pairs grids reproduced all 15 and 3 net Sharpes exactly. Their respective maximum raw Sharpes were +0.5668 and −3.4862 in both runs. These maxima enter the historical mixed-family DSR. The published and corrected Sharpe, 95% interval, DSR and decision are tabulated for all 42 strategy-window comparisons. [Full equity rerun](alphaforge-python/research/EQUITY_RERUN_2026-12-04.csv) Full-sample bootstrap intervals are now seeded without Python's per-process hash salt. The gate rows above are unchanged. [Seeding correction](alphaforge-python/research/SEEDING_ADDENDUM_2026-12-04.md)
