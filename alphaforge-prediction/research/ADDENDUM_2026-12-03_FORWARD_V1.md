# Kalshi forward cohort v1 | 2026-12-03 UTC

Prospective addendum to §9 of PREDICTION_MARKETS_DESIGN.md (SHA-256
6a747a6291ba80422a1f65090249657947fae356610c1606f07dbab7b367b430).
Filed before v1 collection. The historical local cohort v0 is closed. Its
entry rule label includes the string “v1”, which predates this cohort.
Its exploratory observations informed this protocol and are excluded from it.

## Registration and entry

Start an empty paper_v1 journal. Use the first page of 200 open events on each
existing scheduled placement sweep, the non-MVE categories, positive volume,
45-day maximum to close and half-fee series in forward_rule.json (SHA-256
b2d7b1eb361b86a09d26092c08161975f5fff01128d532d5038fdeb57012a659).
Require a nonempty event ID and a two-sided YES quote strictly within (0,1),
bid ≤ ask. Use midpoint p for selection and the market forecast. Fade p ≤ .15
and back p > .85, consistent with the original bucket boundaries. Record the
strategy's YES probability q = max(0,p−.03) for a fade and min(1,p+.03) for a
back. This fixed shift operationalizes the original three-point effect.
Timestamp and persist p, q, side, both quotes and fee before settlement.

Buy YES at the YES ask, buy NO at 1 − YES bid. Assume ten contracts at the
displayed price with no verified depth. Charge §6's cent-rounded fee on that
quote, record the doubled-fee sensitivity, and hold to binary resolution.
Only paper P&L can be estimated under this size assumption.

Enroll one contract per event across both arms and across sweeps. Exclude all
historical v0 event IDs. Among eligible siblings in the same first eligible
sweep, choose the first ticker in lexical order. Stop enrollment in each arm
at its first 1,500 admitted events. One event is at most 1/1,500 of an arm
at the final analysis. Freeze the enrollment order regardless of subsequent
outcomes. Analyze only once all 3,000 enrolled events settle. Unresolved or
void events keep the endpoint incomplete; never replace them opportunistically.

## Power and decision

Assume independent events, a fair longshot win probability .15 and a true
probability .12 (favorites are symmetric using NO). At one-sided alpha .025,
1,500 events give an exact binomial critical count of ≤197 wins, size .02194
and power .91646 per arm. At .10 versus .07, the critical count is ≤127, size
.02438 and power .98685. The latter equals the mirrored .90 vs .93 case.
The normal design calculation binary_mde(−.03,.15,power=.9,alpha=.05)
gives 1,385 events. These counts budget for the directional tests. They do
not guarantee equivalent power for joint profitability or forecast scores.
The original ~716–843 estimates concern 80% per-cell power with different
base rates. 200 settled sibling contracts did not meet these designs.

With one selected ticker per event, an event contributes a single Bernoulli
draw. Under independent events at their individual fair midpoints, compute
the exact Poisson-binomial probability of the observed counter-FLB win count
and its lower tail for each arm (YES wins for fades, NO wins for backs).
Require each one-sided tail ≤ .025. Shared macro exposures across different
events may violate this model. Report the assumption with the result.

Resample entire events with replacement within each arm (5,000 draws, seed 0),
report percentile 95% intervals for mean directional calibration edge and paired
Brier improvement, (p−y)^2 − (q−y)^2, y the realized YES outcome. Require the
lower endpoints of both statistics above zero in both arms, and aggregate
net P&L after booked fees above zero. Publish the separate doubled-fee P&L.
While accumulating, report descriptive results and no success. On completion,
any missed requirement is a failure. Changing the forecast, cap, target,
population or rule starts another pre-registered cohort.

These changes make passing harder overall. They charge the spread, prevent
one event from dominating the sample, replace the duplicated calibration
condition with an actual forecast comparison and require both arms to
replicate at a single pre-specified endpoint. The price definition and the
event-level sampling also change the population; their effects on measured
returns have no guaranteed sign. The historical Phase 1 verdict stands.
