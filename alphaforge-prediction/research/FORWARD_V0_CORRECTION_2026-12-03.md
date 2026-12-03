# Frozen local v0 record | correction dated 2026-12-03

The append-only journal is the transaction record. Its 817 rows comprise 694
distinct entries, 123 settlements and 571 open entries. Every entry carries
the historical label provisional-FLB-forward-v1-nonMVE. The August 13
scorecard, a derivative, reported 687 entries, 564 open, and the default
provisional-FLB-v0 label. The final seven entries were placed on August 13.
The scorer used its configured rule label and its in-memory journal snapshot;
the spool has no evidence identifying exactly when a concurrent process loaded
that snapshot. The two artifacts agree on the settled sample. A remote
journal was unavailable for comparison. Frozen compressed copies preserve
the original local bytes, including the scorecard as rendered to JSON.

Run `python -m research.audit_forward_v0` from alphaforge-prediction.
The decompressed journal SHA-256 is
5521751d6ae122c3031d31cd28cae4d220b63a6fe7ca86d39acd8fe027d3f621.

The settled contracts span 32 events. NEXTODNI, NEXTAG and NEXTUKPM account
for 23, 21 and 20 contracts respectively (64/123). Across 117 longshots
and 31 events, zero resolved YES. At the journal's fair YES probabilities,
the exact probability of zero is .04830 under independent contracts. It is
.02485 if distinct events are independent and every set of siblings is
mutually exclusive, using the product across events of (1 − sum of sibling
probabilities). If sibling outcomes nest, the product of (1 − max sibling
probability) gives .22763. The journal does not establish their joint law.
The .025–.048 range compares two specific null models; it is not a
model-free significance claim. Six favorites all resolved YES. No strategy
probabilities were recorded before settlement, so a strategy Brier comparison
is unavailable retrospectively.

Legacy selection accepted finite quotes with boundary values and used the
last trade or a midpoint for paper entry. Among the 123 settlements, 40
NO buys had zero YES bid (implied NO ask 1.00), while 3 YES buys had YES
ask 1.00. Each lacked an interior price on the purchased side. The journal
does not record depth or why the venue returned those boundary quotes.
Total historical net P&L was +$28.79 after modeled fees (+$26.76 at doubled
fees). Restricting both methods to the same 80 eligible entries gives
+$24.95 as booked and +$16.95 at the saved side quote, with fees recomputed.
This sensitivity assumes ten contracts fill at that price. The available
data cannot verify depth or fillability. The historical forward result is
exploratory and inconclusive. No v0 observations count toward the v1 gate.

## Prospective entry point

From alphaforge-prediction, `python -m research.forward_v1 scorecard` reports
the registered prospective cohort. Explicit `place` and `reconcile` commands
operate exclusively under data/paper_v1/paper/. The historical paper_trader
CLI rejects new v0 placements and settlements. This correction does not
activate a scheduler or start collecting observations.
