# Kalshi forward cohort v1 feasibility · 2026-12-04

**Substrate #10 v1 is infeasible as registered.** The projected time to enroll 1,500 events in each arm is more than 12 months. This note does not change the [v1 pre-registration](ADDENDUM_2026-12-03_FORWARD_V1.md).

**Requirement.** v1 stops each arm at 1,500 distinct events. At one-sided α .025, 1,500 events give power .916 per arm for a true longshot rate of .12 against a fair .15 (exact binomial, critical count ≤197). The normal approximation needs 1,385. To fill both arms within 12 months, each arm needs about 4.1 new qualifying events per day.

**Measurement.** Only public read-only market metadata was used, fetched at 2026-12-04 09:03 UTC. It covers all 19,758 open events (99 pages of 200). It also covers 143,768 events with a market closing in the previous 30 days; that settled fetch stopped at 717 pages because the disk was nearly full. The registered selection code (`ForwardV1.place`, rule SHA-256 `b2d7b1eb…`) ran over the saved pages. Entries were kept in memory and nothing was journalled.

| Sweep scope | Qualifying events | Fade (buy NO) | Back (buy YES) |
|---|---:|---:|---:|
| First page of 200 open events (registered) | 9 | 8 | 1 |
| Same filters, all 99 pages | 2,715 | 2,012 | 703 |

A second live sweep of the first page returned the same 9 events. Seven were Science and Technology events and two were Sports events.

**Why the first page binds.** The events feed lists open events mostly by final close date, latest first. Every event on the first page closes on or after 2027-11-01. Those events qualify only through a sub-market that expires within the 45-day cap. Suppose the current first page is swept three times a day for a year, and every candidate is assumed to be in a bucket. At most 25 distinct events would qualify: 11 at the first sweep, then about 0.04 a day. In a more generous case, all 41 first-page events that listed a market in the last 30 days count as new qualifying arrivals. Even then the ceiling is about 525 events a year, or 1.4 a day across both arms. At that ceiling, filling one arm would take at least 2.9 years. At the measured mix of 8 fades to 1 back, the back arm would take many times longer.

The 30-day history shows that the venue has enough events. Across all pages, an average of at least 4,700 eligible events a day entered the 45-day window. Prices were not checked for this count, and it is a lower bound because the settled fetch is incomplete. The registered sweep does not reach those events. Under the addendum's own terms, changing the sweep would start another pre-registered cohort.

**v0 record.** The 571 open v0 positions are to be reconciled into a separate appendix to the frozen v0 record. That appendix takes settlements only and no new entries. `frozen_v0/` stays byte-for-byte untouched. The retired v0 CLI rejects settlements, and no settlements-only command for the appendix exists yet.
