"""Read the frozen 2026-12-03 local journal; emit a deterministic v0 audit."""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from signals.strategy import fee_dollars

DIRECTORY = Path(__file__).with_name("frozen_v0")
JOURNAL_HASH = "5521751d6ae122c3031d31cd28cae4d220b63a6fe7ca86d39acd8fe027d3f621"


def read_frozen_journal():
    data = gzip.decompress((DIRECTORY / "journal.jsonl.gz").read_bytes())
    if hashlib.sha256(data).hexdigest() != JOURNAL_HASH:
        raise ValueError("v0 journal hash mismatch")
    return [json.loads(line) for line in data.splitlines()]


def audit():
    rows = read_frozen_journal()
    entries = {r["ticker"]: r for r in rows if r["kind"] == "entry"}
    settlements = [r for r in rows if r["kind"] == "settle"]
    if len(rows) != len(entries) + len(settlements) or len({s["ticker"] for s in settlements}) != len(settlements):
        raise ValueError("duplicate or unrecognized frozen v0 record")
    quoted = booked = 0.0
    event_counts = Counter()
    blocked = Counter()
    longshots = defaultdict(list)
    n_longshot_wins = 0
    for s in settlements:
        e = entries[s["ticker"]]
        event = e["event_ticker"]
        event_counts[event] += 1
        if e["side"] == "no":
            longshots[event].append(e["implied_prob"])
            n_longshot_wins += s["outcome_yes"]
        bid, ask = e["yes_bid"], e["yes_ask"]
        cost = ask if e["side"] == "yes" else 1.0 - bid
        if not (0 <= bid <= ask <= 1 and 0 < cost < 1):
            blocked[e["side"]] += 1
            continue
        n = e["stake_contracts"]
        quoted += n * (s["gross_payout"] - cost) - fee_dollars(cost, n, sp_nasdaq=e["sp_nasdaq"])
        booked += s["net_pnl"]
    if n_longshot_wins != 0:
        raise ValueError("frozen record no longer matches zero-win audit")
    return {
        "sha256": JOURNAL_HASH, "placed": len(entries), "resolved": len(settlements),
        "open": len(entries) - len(settlements), "resolved_events": len(event_counts),
        "top_three_event_counts": event_counts.most_common(3),
        "entry_rule_labels": dict(Counter(e["rule_name"] for e in entries.values())),
        "longshot_events": len(longshots), "longshot_yes_wins": n_longshot_wins,
        "longshot_contracts": sum(map(len, longshots.values())),
        "zero_yes_probability_assuming_independent_events": {
            "independent_sibling_outcomes": math.prod(1-p for ps in longshots.values() for p in ps),
            "mutually_exclusive_siblings": math.prod(max(0., 1-sum(ps)) for ps in longshots.values()),
            "nested_siblings_upper_bound": math.prod(1-max(ps) for ps in longshots.values())},
        "net_as_booked_all": round(sum(s["net_pnl"] for s in settlements), 2),
        "no_executable_side_by_purchase": dict(blocked),
        "valid_quoted_sides": len(settlements) - blocked.total(),
        "net_as_booked_valid_quotes": round(booked, 2),
        "net_repriced_valid_quotes": round(quoted, 2),
    }


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
