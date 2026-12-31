# Stage 3 — Decide the bar · decision memo · 2026-12-31

**DRAFT for the owner's decision. This is not a pre-registration and changes nothing registered.** It uses power simulations on noise and the public Kalshi market metadata recorded on 2026-12-04. No strategy returns and no out-of-sample results were read for it.

## The decision to make

Ten substrates were tested and none passed its pre-registered gate. Five are inconclusive because the gate could detect only large effects: the minimum detectable true Sharpe at 80% power is 4.04 for the equity design and 2.40 for VIX-like designs ([README](../README.md#current-status--2026-12-04), [overview §21](AlphaForge_Project_Overview.md)). Kalshi v1 cannot reach its sample size as registered ([feasibility note](../alphaforge-prediction/research/V1_FEASIBILITY_2026-12-04.md)). The owner has to choose what test, if any, to register next, with its power known before any data is examined.

## Detection floor by trials and test length

Same gate and noise as the [December equity calibration](../alphaforge-gauntlet/reports/EQUITY_CALIBRATION_2026-12-03.md). DSR > 0.95, a positive bootstrap interval and a positive Sharpe are required in both halves. The noise is 8,383 days of SPY returns. Each cell uses 10,000 simulated window pairs. Full grid, Monte Carlo bands and limits: [mde_grid_2026-12-31.md](../alphaforge-gauntlet/power/out/mde_grid_2026-12-31.md).

| Minimum detectable true Sharpe, 80% power | 5-year halves | 10-year halves | 15-year halves |
|---|---:|---:|---:|
| 1 trial | 1.37 | 0.94 | 0.76 |
| 3 trials | 1.73 | 1.19 | 0.96 |
| 6 trials | 1.97 | 1.35 | 1.09 |
| 10 trials | 2.12 | 1.44 | 1.17 |
| 28 trials | 2.38 | 1.61 | 1.30 |

Monte Carlo error is about ±0.02 per cell. Re-run on the equity design, the same code gives 4.02 (reported 4.04). Read the 15-year column as optimistic: both halves resample one 33-year noise pool, and 21-day blocks break up longer volatility regimes.

## Option A — a new Kalshi cohort that sweeps all pages

**Supply (measured 2026-12-04, not re-measured).** With v1's filters, the first page admitted 9 events (8 fade, 1 back). All 99 pages admitted 2,715 (2,012 fade, 703 back). A fresh sweep on 2026-12-31 failed: from this network the system resolver returns a Reliance Jio address for `api.elections.kalshi.com` (public resolvers return CloudFront addresses) and connections time out. No workaround was attempted. The measurement script is committed and tested offline: [all_pages_supply.py](../alphaforge-prediction/research/feasibility/all_pages_supply.py). It needs two sweeps at least six hours apart, run from a host that reaches the API.

**ETA per arm (projection, not measurement).**
- Fade: the December 4 stock alone (2,012) exceeds 1,500. If supply today is similar, the first all-pages sweep fills the arm.
- Back: the first sweep would admit about 703, leaving 797. The rate of new qualifying back events was not measured. Filling the arm in 30 days needs 27 new back events a day, in 90 days 9 a day, in a year 2.2 a day. The December 4 note found at least 4,700 category-eligible events a day entering the 45-day window, but it did not check prices, quotes or volume.
- Endpoint: analysis waits until every enrolled event settles. Events close within 45 days of entry, so completion is the fill date plus at most about 45 days, plus settlement lag.

**Power per arm** (exact one-sided binomial at α = .025, fair .15 against true .12, independent events):

| Target | Exact: first N | Exact: N above which power never falls below the target | Normal approximation (`binary_mde`) |
|---|---:|---:|---:|
| 80% | 1,031 | 1,089 | 1,053 |
| 90% | 1,374 | 1,424 | 1,385 |

At 1,500 per arm the registered figures reproduce: critical count ≤ 197, size .02194, power .91646. For .10 against .07, power stays above 80% from 742 events and above 90% from 964. Under the same independence assumption, a target of about 1,100 per arm is defensible for 80% power if it is registered before collection. It would leave about 400 back events after the first sweep.

**Main uncertainty: dependence, not supply.** An arm filled in one sweep is a single cross-section: whatever series are open that day, all closing within 45 days. Series and category concentration was not recorded on December 4; the script reports both. Same-day sports events, daily weather markets and crypto price ranges can share drivers. The registered test treats events as independent, so clustering makes its size and power optimistic. The power figures also assume a fair rate of .15. The cohort's actual prices are spread over (0, .15], and the script reports the median per arm.

**Operations.** Nothing in the repository shows that a VPS was stood up. [DEPLOY.md](../alphaforge-prediction/deploy/DEPLOY.md), the crontab and [deadman.py](../alphaforge-prediction/deploy/deadman.py) target the v0 trader. Their entrypoint `scripts/run_paper_trader.sh` calls the retired v0 CLI, which exits with status 2, so that image would fail every placement. A new cohort needs its own protocol, journal directory, wrapper, cron lines and dead-man paths, on a host that reaches the API. Whether collecting from outside the current network is acceptable under Kalshi's terms and local rules is for the owner to decide.

## Option B — fewer trials and longer test windows for weak premia

The roadmap proposes ≤ 6 trials and ≥ 15 years of test data per half. In the grid above, that gives a floor of 0.76–1.09 at 80% power for 1–6 trials, slightly below the roadmap's 1.0–1.3. Effects in the 0.5–1.0 range are still hard to detect. At 6 trials and 15-year halves, power is 2% at a true Sharpe of 0.5, 24% at 0.75 and 68% at 1.0. A single trial reaches 35%, 79% and 97%.

**Data-snooping constraint.** The three candidates were chosen from results on data already examined. The VRP filter used March 2004–2014 in-sample with out-of-sample windows 2015–2019 and 2020 to date ([VIX design](../alphaforge-vix/research/VIX_DESIGN.md)). The condor premium came from 2004–2014 ([verdict](../alphaforge-options/research/PHASE1_VERDICT.md)). PEAD's positive IC covers 2012–2026, both out-of-sample windows included ([verdict](../alphaforge-pead/research/PHASE1_VERDICT.md)). A test on those years would not be confirmatory, and neither would a portfolio of them.

**What untouched data would mean for timelines.**
- *Forward paper run.* Two 15-year halves take 30 years; two 5-year halves take 10.
- *Older history on free data.* SPY begins in 1993 and VIX is back-calculated to 1990. Both are needed, which leaves about 11 untouched years (1993–2003) for VRP and condor P&L, or halves of about 5.5 years. The floor is then near the 5-year column, 1.37–1.97 for 1–6 trials. VIX futures start in March 2004 and the ETPs later, so before 2004 only modelled index or option P&L could be tested, as in the condor study.
- *Paid history.* PEAD before XBRL (about 2009) needs paid fundamentals and prices. With 1975–2008, two 15-year halves are possible. PEAD was first documented in that period (Bernard and Thomas, 1989), so this replicates a published effect rather than checking the project's selection.
- A combined portfolio can only use the window that all its components share. On free data PEAD has no untouched years before 2009, so the three-effect portfolio has no common untouched window at all.

## Option C — stop opening new substrates

Keep the stack and its dated corrections as the record. Remaining work is the v0 settlements-only appendix, which has no command yet ([v1 note](../alphaforge-prediction/research/V1_FEASIBILITY_2026-12-04.md)). This costs nothing new and leaves the question unresolved.

## What any new registration must fix in advance

- **Trial count.** Count every variant, including sizing, cost and filter variants. Look up the floor in the grid before filing.
- **Windows.** Name exact dates and state why each is untouched by earlier work, or name the forward start date.
- **Target N and stopping rule.** Fix the target, one analysis at completion, and the handling of void or unresolved events. No early looks.
- **Sweep definition.** State every page, the page size, the cadence (v1 uses 3 a day), any per-sweep or per-series admission cap, and the tie-break among siblings.
- **Dependence.** Cap events per series, or resample by series, and state the effective-N assumption.
- **Feasibility and operations.** Measure supply and arrivals first, from the host that will run the cohort. Have the wrapper, cron, alerts and journal backup working before the start date.

## Recommendation (a recommendation only; the decision is the owner's)

Option A is the only option that could produce a confirmatory result within months. Even so, it should not be registered until three things are done. First, the committed script has measured supply and back-arm arrivals from a host that reaches the API. Second, the registration caps events per series and uses series-level inference, so that a one-sweep fill does not stand in for independent evidence. Third, the deploy wrapper and alerts point at the new cohort. If the owner does not want to run a host, choose Option C. Option B, as written, cannot be met on free data without reusing examined years. The only form that meets it is a single-trial PEAD replication on paid pre-2009 data (floor 0.76 at 80% power), a different and costlier project.
