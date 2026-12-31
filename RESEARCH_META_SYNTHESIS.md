# AlphaForge cross-substrate synthesis

## Correction issued 2026-12-03

The June 15 synthesis recorded eight closed failures. Its inference that retail alpha was structurally inaccessible is withdrawn. A gate failure answers a deployment question under specific rules. Deciding which economic effects those rules could reliably detect requires a power calculation matched to the data, window lengths and trial family.

| # | Investigation | Recorded decision and December interpretation |
|---|---|---|
| 1 | US equity factors and combinations | Closed failed. Corrected results give 0/9 single factors and 0/4 combinations. |
| 2 | US equity MV at lower turnover | Closed failed. Corrected results give 0/8 variants. The original monthly comparator credited costs on shorts. |
| 3 | Crypto funding carry | Closed failed. Funding predictability did not clear the net-return and deflation requirements. |
| 4 | BTC order-book microstructure | Phase 0 uncertified in the reviewed record. A prospective amendment governs any future Phase 1 screen. |
| 5 | Post-earnings announcement drift | Closed failed. Short out-of-sample histories leave the size of a possible edge unresolved. |
| 6 | Indian equity flow | Closed failed. The tested out-of-sample returns reversed sign. |
| 7 | VIX variance-risk premium | Closed failed. The evaluation was underpowered for modest Sharpes. |
| 8 | VIX ETP sizing | Closed failed. The sizing experiment provided no qualifying result. |
| 9 | SPY iron condors | Closed failed. The proposed conditioning signal missed its decision criteria. |
| 10 | Kalshi favorite–longshot bias | Phase 1 inconclusive. The local v0 paper journal is frozen at 123 settlements across 32 events. V1 is pre-registered. |

## Why the equity diagnosis changed

The historical monthly MV overlay shorted factor return streams after subtracting costs. Negation therefore turned a charge into income. On the original universe with corrected accounting and gross-return fitting, its two out-of-sample FF5-adjusted Sharpes dropped from the published +3.06 / +2.43 to −1.25 / −0.27. Correcting point-in-time eligibility and marking already-held names on available post-removal prices gave +0.28 / −0.12, and +0.23 / −0.13 after the [2026-12-31 RSI warm-up fix](alphaforge-python/research/TIE_ORDER_ADDENDUM_2026-12-31.md). The new result misses the gate in both windows. The reversal of modeled costs explains the historical near-pass. The annualized Sharpes alone cannot establish the existence of a short-horizon anomaly. [Accounting audit and counterfactuals](alphaforge-python/research/MV_ACCOUNTING_ADDENDUM_2026-12-03.md)

The return replay, the sensitivity of DSR to its inputs, and a power simulation answer different questions. They share assumptions, including the two windows and the 0.95 threshold. The claim that they independently established a market-wide null is withdrawn. The fill reconciliation also has a small paper-broker sample and cannot identify market impact. [Scope of the equity data correction](alphaforge-python/research/EQUITY_DATA_ADDENDUM_2026-12-03.md)

## Trial families matter

The historical 0/96 flips audit varied four implementations of DSR over a synthetic grid. It did not cover the Tier 1 mixture of 18 full-period factor alpha Sharpes, two best-of-grid raw Sharpes and four full-period combination Sharpes that include training observations. On the original grid, comparing count-only DSR with the historical mixed-family dispersion changes **13/96** decisions. On the published MV return, the canonical empirical DSR reproduces 0.920 / 0.701 while canonical count-only DSR with Gaussian moments yields 0.989 / 0.924. The corrected MV returns fail under either estimator. The alternative estimators are sensitivity analyses of the historical rule. [Trial family comparison and recorded inputs](alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md)

## Minimum detectable annualized Sharpe

These are simulated true Sharpes needed for the stated detection probability. Observed point estimates below a detection floor do not establish a population Sharpe of zero. Each row is conditional on the return-noise model and gate specified for that configuration.

| Configuration | Trials | OOS length per half | 50% power | 80% power |
|---|---:|---|---:|---:|
| Historical generous configuration | 1 | 10 years | 0.69 | 0.93 |
| VIX-like | 28 | 5 years | 1.91 | 2.40 |
| VIX-long | 28 | 10 years | 1.36 | 1.66 |
| PEAD-like | 10 | ~1.2 years | >3.5 | >3.5 |
| Equity, canonical count-only DSR | 24 | 501 and 502 sessions | 3.04 | 4.04 |
| Equity, historical mixed-family dispersion held fixed | 24 | 501 and 502 sessions | 3.56 | 4.63 |

The equity calibration observed zero detections in 600 simulated pairs at a true annual Sharpe of 1. In the positive control, none of six published Ken French premia passed both equity windows. None passed both 31-year halves of the long-history test either. The equity result is inconclusive for economically plausible effects. The VIX sizing trials also remain underpowered for modest premia. Their closed-failed decisions stand, while the June designation of a “real null” is withdrawn. [Equity simulation and French control results](alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md) · [Original calibration](alphaforge-gauntlet/power/out/mde_calibration.md)

## Open investigations

For microstructure, the original selection rule produced at least one false survivor in approximately 59% of simulated null families under design coverage and 98% under broken coverage. The amended rule specifies uncertainty-adjusted horizon selection and simultaneous intervals before future collection. For prediction markets, the retrospective zero-win tail depends on dependence among sibling contracts. The new protocol admits one contract ticker per event, records a separate forecast and purchases at the quoted side. [Microstructure addendum](alphaforge-microstructure/research/PHASE1_ADDENDUM_2026-12-03.md) · [Prediction-market addendum](alphaforge-prediction/research/ADDENDUM_2026-12-03_FORWARD_V1.md)
