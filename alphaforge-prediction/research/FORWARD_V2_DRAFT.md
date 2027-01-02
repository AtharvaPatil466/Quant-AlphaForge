# Kalshi forward cohort v2 · DRAFT registration · prepared 2027-01-02

**DRAFT. Not filed, not hashed, not registered. No v2 data has been collected.**
Nothing registered changes. v1 ([ADDENDUM_2026-12-03_FORWARD_V1.md](ADDENDUM_2026-12-03_FORWARD_V1.md))
stays as filed and is infeasible as registered. Values in [brackets] are filled
in at filing from measurements made on the collection host (see "Filing
procedure" below). Only the "Protocol" section is the text to be filed.

## Why a v2, and what it changes

- **v1 can't fill.** v1's first-page sweep admits about 9 events against the 1,500 it needs per arm
  ([V1 feasibility](V1_FEASIBILITY_2026-12-04.md)). An all-pages sweep on 2026-12-04 would have admitted 2,012 fade and 703 back events
  ([Stage 3 memo](../../docs/STAGE3_DECISION_MEMO_2026-12-31.md), Option A).
- **v1's test overstates significance on a cohort filled in a few sweeps.** Such an arm is largely one cross-section, with many events from the same series: daily weather, crypto price ranges, same-day sports.
  - The [v2 dependence study](../../alphaforge-gauntlet/power/out/v2_dependence_power_2027-01-02.md) ran v1's test, which treats events as independent, on such cohorts.
  - With heavy series concentration, N = 1,100 per arm and a nominal 2.5% level, it rejected a true null 17.4% of the time at an intra-series correlation (ICC) of .05, and 33.8% at .20.
- **v2 admits at most one event per series per arm.** The exact test on such a cohort kept its size at or below .0261 in all 120 cap-1 cells of the study (ICC 0–.20), because no two kept events share a series. It still assumes that different series are independent.

**Changes from v1:**
- every page is swept instead of the first;
- at most one event per series per arm;
- a target N derived from the measured price mix;
- the directional test is `afgauntlet.binary.series_capped_win_test` at cap 1.

The admission filters, prices, forecast, fees, size, bootstrap and P&L requirements are v1's.

## Protocol (the text to be filed)

### Registration and entry

Start an empty forward_v2 journal (`data/forward_v2/`) on [start date, UTC].
Each scheduled sweep, [3] a day 8 hours apart, reads every page of open events
with nested markets, 200 events per page, until the cursor ends. A sweep in
which any page fails admits nothing. Use the non-MVE categories, positive
volume, 45-day maximum to close and half-fee series of forward_rule.json
(SHA-256 b2d7b1eb361b86a09d26092c08161975f5fff01128d532d5038fdeb57012a659),
as v1 does. Require a nonempty event ID and a two-sided YES quote strictly
within (0,1), bid ≤ ask. Use the midpoint p for selection and the market
forecast. Fade p ≤ .15 and back p > .85. Record the strategy's YES probability
q = max(0, p − .03) for a fade and min(1, p + .03) for a back. Buy YES at the
YES ask and NO at 1 − YES bid, ten contracts at the displayed price with no
verified depth. Charge §6's cent-rounded fee on that quote, record the
doubled-fee sensitivity, and hold to binary resolution. Timestamp and persist
p, q, side, both quotes and fee before settlement.

Enroll one contract per event across both arms and all sweeps. Exclude all
historical v0 event IDs (v1 enrolled no events). An event's series is its
series_ticker; events with an empty series_ticker count as one series. Enroll
at most one event per series in each arm over the whole cohort. Within a
sweep, take qualifying markets in lexical ticker order and admit a market when
its event is not yet enrolled, its arm is below target and its series has no
event in that arm. A skipped market does not use up its event. Stop
enrollment in each arm at its first [N] admitted events. Freeze the enrollment
order regardless of subsequent outcomes. Analyze only once all 2 × [N]
enrolled events settle. Unresolved or void events keep the endpoint
incomplete; never replace them.

The parameters are in research/forward_v2_rule.json (SHA-256 [rule hash]) and
the harness is research/forward_v2.py, with statistics from afgauntlet 1.2.0.

### Power and decision

In each arm the directional test is `series_capped_win_test` at cap 1: the
exact Poisson-binomial lower tail of the count of counter-FLB outcomes (YES for
fades, NO for backs) at the events' fair midpoints (p for fades, 1 − p for
backs). Require each arm's tail ≤ .025. The tail is exact if different series
are independent, whatever the dependence inside a series. Dependence across
series, for example one crypto move affecting several price-range series, is
not covered. Report the category mix and the largest category share with the
result.

The planning alternative is true adverse rate = max(0, fair − .03), v1's
three-point shift. At the measured price mix ([measurement file and date]),
[N] events per arm give exact power [≥ .90] in each arm under it. Under the
more conservative alternative, true = 0.8 × fair, the same N gives
[fade power] and [back power]. Both come from
alphaforge-gauntlet/power/run_v2_dependence_power.py.

Also require, as in v1: resample events (one per series, so whole series) with
replacement within each arm, 5,000 draws, seed 0, and report percentile 95%
intervals for the mean directional calibration edge and the paired Brier
improvement, (p−y)² − (q−y)², where y is the realized YES outcome. Require the
lower endpoints of both statistics above zero in both arms, and aggregate net
P&L after booked fees above zero. Publish the separate doubled-fee P&L. While
accumulating, report descriptive results only, with no p-values, no intervals
and no success. On completion, any
missed requirement is a failure. Changing the forecast, cap, target,
population or rule starts another pre-registered cohort.

## Defaults chosen in this draft, and the alternatives (not filed)

All numbers below come from the v2 dependence study. The baseline price mix there is uniform over (0, .15].

1. **Alternative: absolute three-point, as in v1.**
   - It is the effect the design and v1 already name.
   - Under it, every event priced at .03 or below is a certain loser, which is a strong claim for 1–3 cent longshots.
   - The relative alternative (true = 0.8 × fair) is more conservative and needs far more events. For 90% power at the baseline mix it needs 2,894 per arm against 869, and N = 869 gives it power .43.
   - Registering the relative alternative would need at least as many distinct series per arm as events, which the 2026-12-04 stock did not reach in either arm.
2. **Power target: 90%.**
   - At the baseline mix that is 869 events per arm, against 662 for 80%. The extra events leave margin because the price mix is unmeasured.
   - If prices sit in .10–.15, 869 gives only .79 under the absolute alternative, so the filed N must come from the measured mix.
3. **Cap: 1.**
   - In the study, cap 2 kept size within tolerance up to ICC .10, and cap 3 only up to .02–.05.
   - ICC has not been measured, and the repository has no method for bounding it, so a cap above 1 can't be justified yet.
4. **Both arms must pass, as in v1.**
   - If the back arm has too few distinct series, the owner could register fade as the only confirmatory arm and report back descriptively.
   - That is a registration choice, made before collection.

## Filing procedure (not filed)

1. **Host and terms.**
   - Set up the collection host and check that it reaches `api.elections.kalshi.com` ([DEPLOY.md](../deploy/DEPLOY.md)).
   - The owner decides whether collecting from that host is acceptable under Kalshi's terms and local rules.
   - The API is unreachable from the development machine: its resolver returns a Reliance Jio address and connections time out.
2. **Measure supply on that host, from `alphaforge-prediction/`:**

       python3 -m research.feasibility.all_pages_supply fetch SWEEPS/          # twice, at least 6 h apart
       python3 -m research.feasibility.all_pages_supply measure SWEEPS/sweep_A.jsonl.gz SWEEPS/sweep_B.jsonl.gz > measure.json

   Record these fields from `measure.json`:
   - `v2_draft_admission`: events per arm at one per series, and each arm's `adverse_probability_histogram`;
   - `later_sweep.v2_new_events` and `admissions_per_day.*.v2_two_sweep_measured`;
   - `arms.*.categories`.

   `place --dry-run` in the container gives the same admission live.
3. **Derive N from each arm's measured mix, from `alphaforge-gauntlet/power/`:**

       python3 -c "
       import json, run_v2_dependence_power as m
       for arm in ('fade', 'back'):
           h = json.load(open('measure.json'))['v2_draft_admission'][arm]['adverse_probability_histogram']
           levels = [float(p) for p in h]; total = sum(h.values()); weights = [c / total for c in h.values()]
           print(arm, m.required_n(levels, weights, 'absolute'))"

   - [N] is the larger of the two arms' 90% `stable` values.
   - Record each arm's power at [N] under both alternatives, using `m.exact_power(levels, weights, N, 'absolute')` and the same call with `'relative'`.
4. **Feasibility.**
   - File only if, in each arm, the first sweep's v2 admissions plus [accrual horizon, e.g. 90] days of measured v2 arrivals reach [N]. `v2_eta_days_to_draft_target` reports this once `target_per_arm` is set to [N].
   - Otherwise choose one of the following before filing:
     - fade as the only confirmatory arm;
     - an 80% power target stated in advance;
     - a longer accrual horizon stated in advance;
     - Option C.
5. **Record the registration.**
   - Fill in the brackets.
   - In forward_v2_rule.json, set `target_per_arm` and any other changed field, and change `status` to `REGISTERED <date>`.
   - Copy the Protocol section to `research/ADDENDUM_<date>_FORWARD_V2.md`.
   - Set `PROTOCOL`, `PROTOCOL_HASH` and `RULE_HASH` in forward_v2.py to the two files' SHA-256.
   - Commit all of this before the first placement. `place` refuses to run until it is done.
6. **Deploy.** Follow DEPLOY.md, "Forward v2 (after registration)": add the cron lines, set `DEADMAN_V2=1`, and confirm that a dry run on the host ends with `"stopped": null`.
