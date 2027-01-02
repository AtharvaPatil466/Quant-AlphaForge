# AlphaForge

**A quantitative research platform that tests trading hypotheses against pre-registered statistical gates.**

AlphaForge is an end-to-end system for discovering, validating, and trading equity signals — spanning data infrastructure, factor research, multi-agent reinforcement learning, portfolio optimization, and live execution. The distinguishing feature is not the strategies; it's the statistical discipline applied to evaluating them.

## Current status · 2026-12-04

AlphaForge tests trading hypotheses on ten data substrates against pre-registered gates. The gates combine cost-inclusive backtests, deflated Sharpe ratios, bootstrap intervals and replication in two out-of-sample windows. The headline results were audited and corrected in December 2026; the table gives each substrate's current status. The main finding is that the gate's detection floor is above realistic effect sizes at these sample lengths, so the equity, PEAD and VIX failures do not show that those effects are absent.

| # | Substrate | Date | Status | Reason | Record |
|---|---|---|---|---|---|
| 1 | US equity factors (Tier 1) | 2026-12-03 | INCONCLUSIVE — gate underpowered (min detectable Sharpe ≈4.0 at 80% power; gate did not pass any of six Ken French premia) | Corrected rerun: 0/9 single factors and 0/4 combinations pass. | [Writeup](alphaforge-python/research/PHASE6_WRITEUP.md) · [Power](alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md) |
| 1 | MV-21 combination (Tier 1) | 2026-12-03 | CORRECTED — published +3.06/+2.43 was a cost-accounting sign error; corrected +0.23/−0.13 (+0.28/−0.12 before the 2026-12-31 RSI warm-up fix) | Costs are now charged on net stock trades. | [Addendum](alphaforge-python/research/MV_ACCOUNTING_ADDENDUM_2026-12-03.md) · [Rerun](alphaforge-python/research/EQUITY_RERUN_2026-12-04.csv) · [RSI fix](alphaforge-python/research/TIE_ORDER_ADDENDUM_2026-12-31.md) |
| 2 | US equity, lower turnover (Tier 2) | 2026-12-03 | INCONCLUSIVE — gate underpowered (min detectable Sharpe ≈4.0 at 80% power; gate did not pass any of six Ken French premia) | Corrected rerun: 0/8 variants pass. | [Verdict](alphaforge-python/research/TIER2_VERDICT.md) |
| 3 | Crypto funding carry | 2026-05-15 | CLOSED FAILED | Funding predictability did not survive costs and deflation. | [Verdict](alphaforge-crypto/research/CARRY_STUDY_VERDICT.md) |
| 4 | BTC order-book microstructure | 2026-12-04 | CLOSED, NOT RUN | No 30-day Phase 0 window was certified, so Phase 1 never ran. | [Closure](alphaforge-microstructure/research/CLOSURE_2026-12-04.md) |
| 5 | Post-earnings drift (PEAD) | 2026-12-03 | INCONCLUSIVE — gate underpowered (min detectable Sharpe >3.5 at 80% power for its 10-trial, ~300-day design) | 0/10 trials pass; IC positive, DSR below 0.95. | [Verdict](alphaforge-pead/research/PHASE1_VERDICT.md) · [Power](alphaforge-gauntlet/power/out/mde_calibration.md) |
| 6 | Indian equity flow | 2026-05-20 | CLOSED FAILED | Every trial had negative Sharpe in both out-of-sample windows. | [Verdict](alphaforge-india/research/GAUNTLET_VERDICT.md) |
| 7 | VIX variance-risk premium | 2026-12-03 | INCONCLUSIVE — gate underpowered (min detectable Sharpe ≈2.4 at 80% power for its 28-trial design) | 0/28 pass; out-of-sample Sharpes −0.77 to +0.55. | [Verdict](alphaforge-vix/research/GAUNTLET_VERDICT.md) · [Power](alphaforge-gauntlet/power/out/mde_calibration.md) |
| 8 | VIX ETP sizing | 2026-12-03 | INCONCLUSIVE — gate underpowered (same as #7) | Leverage scales mean and volatility equally, so Sharpe matches #7. | [Verdict](alphaforge-vix/research/SUBSTRATE8_VERDICT.md) |
| 9 | SPY iron condors | 2026-05-26 | CLOSED FAILED | Entry VRP did not predict cycle P&L (correlation −0.015, required > 0). | [Verdict](alphaforge-options/research/PHASE1_VERDICT.md) |
| 10 | Kalshi favorite–longshot bias, v0 | 2026-12-03 | consistent with FLB, not established (exact p 0.025–0.23 depending on sibling dependence) | Frozen at 123 settlements across 32 events. | [Correction](alphaforge-prediction/research/FORWARD_V0_CORRECTION_2026-12-03.md) |
| 10 | Kalshi favorite–longshot bias, v1 | 2026-12-04 | INFEASIBLE AS REGISTERED | Its first-page sweep admits 9 events now and at most ~525 a year; it needs 1,500 per arm. | [Feasibility](alphaforge-prediction/research/V1_FEASIBILITY_2026-12-04.md) |
| 10 | Kalshi favorite–longshot bias, v2 | 2027-01-02 | DRAFT, not registered | Sweeps every page and admits one event per series per arm, so its exact test stays valid when events in a series move together. Filing waits on a supply measurement from a host that reaches the Kalshi API. | [Draft](alphaforge-prediction/research/FORWARD_V2_DRAFT.md) · [Power](alphaforge-gauntlet/power/out/v2_dependence_power_2027-01-02.md) |

No strategy is deployed. Equity execution remains halted.

---

## What This Project Demonstrates

### 1. Survivorship-Bias-Free Universe Construction
Built a **point-in-time S&P 500 membership log** (2010–2026) by walking 2,811 Wikipedia revisions, parsing multi-format constituent tables across 15 years of wikitext format drift, and resolving corporate identity via SEC EDGAR CIK numbers. The result: **837 membership events** (407 removals, 352 additions, 78 renames) validated against 12 hand-verified spot-check fixtures and cross-checked against an independent Wikipedia changes table (84% match). [Design memo →](alphaforge-python/data/market/PIT_UNIVERSE_DESIGN.md)

### 2. Honest Statistical Evaluation
Every factor goes through the same gauntlet:
- **Information Coefficient** analysis with decay curves at 5 horizons
- **Quintile-spread long-short backtest** net of a parametric cost model: 1 bp commission + 2 bp fixed half-spread per unit of turnover, plus an impact term of 10 bp × turnover², with no borrow fees. (The square-root impact, Corwin-Schultz spread, and borrow-fee models in `research/cost_model.py` are applied in the capacity study, not in this backtest.)
- **Deflated Sharpe Ratio** (Bailey & López de Prado, 2014) across the full trial set — DSR > 0.95 required
- **Hansen SPA** (2005) and **White's Reality Check** (2000) for data-snooping adjustment
- **Purged + embargoed k-fold CV** (López de Prado, 2018) to prevent label leakage
- **Sector-neutral variant** and **held-out OOS window** with 21-day embargo

### 3. Architecturally Correct Backtesting
The event-driven backtest engine guards against look-ahead at runtime (`BarHistory` raises on future data access), rejects same-bar fills (requires next-bar timestamps), and charges per-fill cash costs. These are runtime checks in that one engine, not type-level guarantees, and the substrate results did not use it: the factor and substrate studies run their own panel backtests, where point-in-time correctness depends on how each study lags its inputs (see [ENGINE_CONSOLIDATION_DESIGN.md](alphaforge-python/backtest/ENGINE_CONSOLIDATION_DESIGN.md) §1).

### 4. Multi-Agent RL with Honest Self-Assessment
Neuroevolution (NSGA-II) + PPO + MAML + HMM regime detection. The rigor report's headline finding: **0% of agents beat equal-weight on the same window.** This is reported honestly, not hidden. The absolute Sharpe of ~1 is entirely beta to a bull market. Rigor report: regenerate with `make marl-rigor` from [marl_rigor.py](alphaforge-marl/research/marl_rigor.py) (written to `alphaforge-marl/research/out/`, which is not committed).

### 5. Production Execution Infrastructure
Live paper trading via Alpaca with a 6-trigger kill switch (drawdown, single-day loss, consecutive losing days, slippage drift, cumulative fill-error drag, liquidity) and a 3-stage unwind ladder. Re-arming requires a human `ACK:` — no automated recovery from blowups. *Currently paused* pending Tier 1 validation.

---

## Sub-projects

| Sub-project | What it is | Status |
|---|---|---|
| [`alphaforge-python`](alphaforge-python/) | Core research stack: PIT S&P 500 universe, factor library, event-driven engine, cost model, optimizer, FastAPI | Frozen. Equity Tier 1 + Tier 2 INCONCLUSIVE — gate underpowered (corrected 2026-12-03; [verdict](alphaforge-python/research/TIER2_VERDICT.md)); data layer still consumed read-only |
| [`alphaforge-marl`](alphaforge-marl/) | NSGA-II neuroevolution + PPO + MAML multi-agent RL with an HMM regime bandit | Frozen. 0% of agents beat equal-weight |
| [`alphaforge-execution`](alphaforge-execution/) | Alpaca paper-trading loop with a 6-trigger kill switch | Frozen. `.halt` engaged, positions flattened 2026-04-25 ([pause note](alphaforge-execution/docs/TIER1_PAUSE.md)) |
| [`alphaforge-crypto`](alphaforge-crypto/) | Binance USDT-M funding-rate carry study | CLOSED FAILED 2026-05-15. 3 of 5 gates failed, DSR 0.62 ([verdict](alphaforge-crypto/research/CARRY_STUDY_VERDICT.md)) |
| [`alphaforge-microstructure`](alphaforge-microstructure/) | BTC-USDT L2 book + trade-tape collector with pre-committed Phase 1-3 designs | CLOSED, NOT RUN 2026-12-04. Phase 0 was never certified; the collector is kept as engineering infrastructure ([closure](alphaforge-microstructure/research/CLOSURE_2026-12-04.md)) |
| [`alphaforge-pead`](alphaforge-pead/) | Post-earnings announcement drift on EDGAR XBRL + the PIT equity universe | INCONCLUSIVE — gate underpowered (2026-12-03). 0 of 10 trials ([verdict](alphaforge-pead/research/PHASE1_VERDICT.md)) |
| [`alphaforge-india`](alphaforge-india/) | NSE delivery-percentage and flow signals on bhavcopy data | CLOSED FAILED 2026-05-20. 0 of 18 trials, OOS sign inversion ([verdict](alphaforge-india/research/GAUNTLET_VERDICT.md)) |
| [`alphaforge-vix`](alphaforge-vix/) | VIX variance-risk-premium harvest via SVXY/VXX (substrates #7 and #8) | INCONCLUSIVE — gate underpowered (2026-12-03). 0 of 28 combos at Phase 3; the #8 resizing leaves Sharpe unchanged ([verdict](alphaforge-vix/research/GAUNTLET_VERDICT.md), [#8](alphaforge-vix/research/SUBSTRATE8_VERDICT.md)) |
| [`alphaforge-options`](alphaforge-options/) | SPY iron condors priced by Black-Scholes reconstruction from VIX + OHLCV | CLOSED FAILED 2026-05-26 at Phase 1. corr(VRP at entry, cycle P&L) = -0.015 ([verdict](alphaforge-options/research/PHASE1_VERDICT.md)) |
| [`alphaforge-prediction`](alphaforge-prediction/) | Kalshi favorite-longshot-bias study + forward paper trader | v0 consistent with FLB, not established; frozen at 123 settlements ([correction](alphaforge-prediction/research/FORWARD_V0_CORRECTION_2026-12-03.md)). v1 infeasible as registered ([feasibility](alphaforge-prediction/research/V1_FEASIBILITY_2026-12-04.md)) |
| [`alphaforge-gauntlet`](alphaforge-gauntlet/) | `afgauntlet`: the shared, tested statistics package (DSR, bootstrap CIs, SPA/Reality Check, purged CV, pre-commit hashing) | Active library behind every new verdict |

---

## Architecture

```
alphaforge-python/          Research engine — the intellectual core
  data/                       PRNG, synthetic data, real-market parquet store
  data/market/pit/            Point-in-time S&P 500 universe (Phase 1)
  factors/                    11 alpha factors with BaseFactor ABC + registry
  backtest/                   JS-parity synthetic demo + event-driven engine
  backtest/event_driven/      Canonical no-look-ahead backtest engine
  optimizer/                  Markowitz mean-variance (SLSQP, Ledoit-Wolf)
  research/                   Factor study, capacity study, TSMOM, pairs, FF5
  strategies/                 Time-series momentum, cointegration pairs
  api/                        FastAPI serving all of the above

alphaforge-marl/            Multi-agent RL framework
  env/                        Gymnasium TradingEnv (57-dim obs, 5/10 actions)
  agents/                     ActorCritic, PPO, MAML, DQN, Ensemble
  evolution/                  NSGA-II, speciation, adaptive mutation
  bandit/                     HMM regime detector + Thompson sampling
  research/                   Rigor report, ablation ladder

alphaforge-execution/       Live paper trading [PAUSED]
  execution/                  Daily loop, Broker ABC, Paper + Alpaca
  risk/                       Pre-trade limits, circuit breakers, kill switch
  strategy/                   Momentum composite, MARL strategy bridge

index.html + *.js           Vanilla JS frontend (no build step, 5 tabs)
```

---

## Quickstart

```bash
git clone <this-repo> alphaforge && cd alphaforge

# Install each sub-project's deps
cd alphaforge-python   && pip install -r requirements.txt && cd ..
cd alphaforge-marl     && pip install -r requirements.txt && cd ..
cd alphaforge-execution && pip install -r requirements.txt && cd ..

# Run the full test matrix (~750 tests across 3 sub-projects)
make tests

# Populate the market-data parquet store (one-off, ~15 min)
cd alphaforge-python && python3 sync_market_data.py && cd ..

# Rebuild every headline research report from deterministic seeds
make all
```

---

## Research results

The current results are the December 2026 corrected reruns on the point-in-time S&P 500 with FF5+UMD residualization ([equity rerun](alphaforge-python/research/EQUITY_RERUN_2026-12-04.csv), [RSI warm-up rerun](alphaforge-python/research/EQUITY_RERUN_2026-12-31_RSI_WARMUP.csv)). Regenerate them with `make factor-study`; outputs land in `alphaforge-python/research/out/` and are not committed.

1. **No single factor, combination or slower variant passes the gate:** 0/9, 0/4 and 0/8.
2. **The published MV-21 near-pass was an accounting error.** Its +3.06 / +2.43 out-of-sample Sharpe came from a cost sign error; corrected, it is +0.23 / −0.13 ([addendum](alphaforge-python/research/MV_ACCOUNTING_ADDENDUM_2026-12-03.md)).
3. **The gate cannot detect realistic effects at these sample lengths.** Its 80%-power floor is a true Sharpe of about 4.0 for the equity design, and none of six published Ken French premia passed it ([calibration](alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md)). The equity results are inconclusive, not evidence that the effects are absent.
4. **MARL agents show no excess Sharpe over equal weight.** Their absolute Sharpe of about 1 is market beta.

The earlier legacy 50-name study (Momentum net Sharpe +0.11, DSR 0.14; equal weight +0.92) used a survivorship-biased universe and is superseded.

---

## Factors

| Factor | Formula | Horizon | Source |
|---|---|---|---|
| Momentum (12-1) | `p[t-21] / p[t-252] − 1` | 12 months | Jegadeesh & Titman (1993) |
| Mean Reversion (5d) | `−(p[t] / p[t-5] − 1)` | 5 days | Lo & MacKinlay (1990) |
| Volume Surge | `(vol5 − vol20) / vol20` | 20 days | Campbell et al. (1993) |
| RSI Divergence | `(RSI14 − 50) / 50` | 14 days | Wilder (1978) |
| Earnings Drift | 10-day return proxy | 10 days | Ball & Brown (1968) |
| Low Volatility | `−σ(returns, 60)` | 60 days | Baker et al. (2011) |
| Amihud Illiquidity | `mean(\|r\| / $vol, 20) × 10⁶` | 20 days | Amihud (2002) |
| Idiosyncratic Volatility | `−σ(residual, 60)` | 60 days | Ang et al. (2006) |
| Residual Reversal (5d) | `−Σ residual_t` | 5 days | Blitz et al. (2011) |
| Risk-Managed Momentum | `mom_12_1 / σ_63` | 12 months | Barroso & Santa-Clara (2015) |
| Long-Horizon Reversal | `−(p[t-21] / p[t-1029] − 1)` | 48 months | De Bondt & Thaler (1985) |

Time-series momentum (Moskowitz, Ooi & Pedersen, 2012) and cointegration pairs trading (Gatev, Goetzmann & Rouwenhorst, 2006) are evaluated as portfolio-level strategies.

---

## Reproducibility

Every headline artifact is regenerable from the local parquet store:

```bash
make all              # rebuild all research reports
make factor-study     # single-factor gauntlet only
make capacity-study   # AUM curve + regime + crowding
make marl-rigor       # MARL trial deflation
make tests            # full test matrix
```

Deterministic seeds are documented in [SEEDS.md](SEEDS.md). The [CI workflow](.github/workflows/research-ci.yml) runs the full test matrix and diffs headline metrics against committed JSON on every push.

---

## Honest Limitations

1. **Survivorship bias in the legacy 50-name universe.** Research results use the PIT S&P 500; the legacy universe remains only for JS-parity demos
2. **No borrow-fee heterogeneity** — flat 25 bp/yr general collateral
3. **No TAQ-calibrated impact** — square-root k = 15 bps is a literature default
4. **No fundamentals** — value/quality factors approximated from OHLCV
5. **226/881 ever-member tickers have no yfinance data** — delisted/restructured gaps
6. **MARL shows no alpha over equal-weight** — frozen.
7. **The gate is underpowered at these sample lengths** — the equity design detects only a true Sharpe of about 4.0 with 80% power.

These are explicitly documented, not hidden. Fixing 1–4 requires data subscriptions (CRSP/Norgate, IBKR stock loan, TAQ) outside the scope of a public repo.

---

## Documentation

| Document | Purpose |
|---|---|
| [TIER1_STATUS.txt](TIER1_STATUS.txt) | Tier 1 master plan and phase log; opens with the 2026-12-03 correction |
| [PHASE6_WRITEUP.md](alphaforge-python/research/PHASE6_WRITEUP.md) | Tier 1 writeup; opens with the 2026-12-03 correction |
| [TIER2_VERDICT.md](alphaforge-python/research/TIER2_VERDICT.md) | Tier 2 verdict; opens with the 2026-12-03 correction |
| [RESEARCH_WRITEUP.md](RESEARCH_WRITEUP.md) | Full research narrative and methodology |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design and technical architecture |
| [LESSONS_LEARNED.md](docs/LESSONS_LEARNED.md) | Engineering lessons from building a PIT universe from scratch |
| [PIT_UNIVERSE_DESIGN.md](alphaforge-python/data/market/PIT_UNIVERSE_DESIGN.md) | 634-line design contract for the S&P 500 universe reconstruction |
| [ENGINE_CONSOLIDATION_DESIGN.md](alphaforge-python/backtest/ENGINE_CONSOLIDATION_DESIGN.md) | Design memo for backtest engine consolidation |
| [SEEDS.md](SEEDS.md) | Per-component deterministic seed manifest |

---

## Not Financial Advice

This is a research project, not a trading recommendation. Live paper trading is for methodology validation only. See [LICENSE](LICENSE).
