# Equity data correction · 2026-12-03

This retrospective correction applies to Phase 4, Phase 5 and Tier 2. The original designs and dated decisions remain historical records. The two out-of-sample windows have already been observed. This rerun provides an accounting and selection audit.

**Eligibility.** The previous PIT study required 756 member observations anywhere in 2016–2025, including dates after selection. Remove that lifetime cutoff. Each factor requires the history in its formula, a current member close and current volume. A short-lived member can enter as soon as that factor is observable. This broadens eligibility and can move results in either direction. The trial list, window dates and numerical pass thresholds stay fixed.

**Valuation.** Use the unmasked adjusted-close panel for already-held names through the next scheduled rebalance, including observed prices after index removal. Carry the last mark across a gap and realize the full change on the next observed close. Missing terminal proceeds or a missing merger exchange ratio cannot be reconstructed from the mark. A permanently missing price contributes zero further marked return. A long position can therefore overstate recovery, and a short can understate its gain. The net direction depends on the holdings. The output records missing held asset-days per single factor. The historical coverage audit identified 226 of 881 ever-members with no prices. Today's constituent mask alone cannot remove that bias.

**Baselines.** Equal weight uses the previous session's eligible names. Random baskets draw only from the eligible names at each rebalance, trade from the next return, and never shuffle the DataFrame's column index in place. These corrections change the benchmark and can move comparisons either way.

**Phase 3 replication.** Its universe loader had the same lifetime cutoff. Minimum history now counts member closes up to the formation date (default one). A missing required factor fails validation. The validation rerun used the same staged local characteristics and daily reference. All three required correlations cleared 0.85 in both runs.

| Factor | Historical correlation | Corrected correlation |
|---|---:|---:|
| MKT | 0.9764 | 0.9771 |
| SMB | 0.6481 | 0.6521 |
| HML | 0.8677 | 0.8600 |
| RMW | 0.2318 | 0.2323 |
| CMA | 0.6440 | 0.6257 |
| UMD | 0.8792 | 0.8805 |

**Phase 4.** The price panel contained 476 names historically and 661 in the correction, both over 2,514 sessions. The per-day eligible count varies. Both the historical and corrected single-factor gate admitted 0 of 9. The values below are annualized FF5-plus-momentum residual Sharpes from sector-neutral holdings. Missing marks count both held legs across the full study.

| Factor | OOS-A old → new | OOS-B old → new | Unpriced held asset-days |
|---|---:|---:|---:|
| Momentum (12-1) | -1.477 → -1.386 | -0.936 → -0.921 | 87 |
| Mean Reversion (5d) | -0.449 → -0.823 | +0.347 → -0.126 | 207 |
| Volume Surge | -1.554 → -1.580 | -1.283 → -1.175 | 167 |
| RSI Divergence | -1.779 → -1.779 | -1.146 → -1.180 | 163 |
| Earnings Drift | -1.323 → -1.335 | -1.242 → -0.927 | 288 |
| Amihud Illiquidity | +0.187 → +0.179 | -0.533 → -0.567 | 84 |
| Idiosyncratic Volatility | -0.452 → -0.487 | -0.173 → -0.186 | 374 |
| Residual Reversal (5d) | -1.826 → -1.930 | -1.628 → -1.880 | 83 |
| Low Volatility | -0.913 → -0.833 | -0.440 → -0.394 | 232 |

Reproduce in `alphaforge-python/` with the Phase 1 membership parquets, quarantine prices and the staged Phase 3 files. Run `research/phase3_validate_ff5.py --reference research/out/phase3_reference_staged.csv --characteristics research/out/phase3_characteristics_staged.csv` with Python. Set `PYTHONHASHSEED=0`, `ALPHAFORGE_FACTOR_STUDY_RESIDUALIZE=1` and `ALPHAFORGE_REFERENCE_FACTORS=research/out/phase3_reference_staged.csv`. Run the TSMOM and pairs study scripts, then `research/factor_study.py` and `research/phase4_gate.py`. A zero-survivor decision exits 1.
