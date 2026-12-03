"""Opt-in forward cohort registered in ADDENDUM_2026-12-03_FORWARD_V1.md."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from research.audit_forward_v0 import read_frozen_journal
from research.paper_trader import (
    Journal, JournalEntry, PaperTrader, PaperTraderConfig, SettlementRecord,
    order_to_journal_entry, settle_entry,
)
from signals.strategy import RuleSpec, fee_dollars, select_orders

TARGET_PER_ARM = 1500
PROTOCOL = Path(__file__).with_name("ADDENDUM_2026-12-03_FORWARD_V1.md")
PROTOCOL_HASH = "292e17f7dd7fa16a965ed9147e8601f661a1d2f5053d6f22e6fa65e98f2b744a"
RULE_FILE = Path(__file__).with_name("forward_rule.json")
RULE_HASH = "b2d7b1eb361b86a09d26092c08161975f5fff01128d532d5038fdeb57012a659"


def registered_rule():
    for path, digest in [(PROTOCOL, PROTOCOL_HASH), (RULE_FILE, RULE_HASH)]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"registered input changed: {path.name}")
    return replace(RuleSpec.from_dict(json.loads(RULE_FILE.read_text())), name="FLB-cohort-v1")


@dataclass
class V1Entry(JournalEntry):
    strategy_yes_probability: float
    fee_at_entry: float
    doubled_fee_at_entry: float
    size_assumption: str
    protocol_hash: str


class V1Journal(Journal):
    entry_type = V1Entry
    strict = True


def fair_count_probability(probabilities, wins):
    """Exact mass and lower tail of an independent-event Poisson-binomial."""
    pmf = np.array([1.0])
    for p in probabilities:
        pmf = np.convolve(pmf, [1.0-p, p])
    return float(pmf[wins]), min(1.0, float(pmf[:wins+1].sum()))


def arm_statistics(resolved, side, *, complete):
    if not resolved:
        return {"events": 0, "passes": False, "calibration_beats_market": False,
                "directional_test_passes": False}
    p = np.array([e.implied_prob for e, _ in resolved])
    q = np.array([e.strategy_yes_probability for e, _ in resolved])
    y = np.array([s.outcome_yes for _, s in resolved])
    market_loss, strategy_loss = (p - y)**2, (q - y)**2
    edge = p - y if side == "no" else y - p
    improvement = market_loss - strategy_loss
    adverse_wins = int(y.sum() if side == "no" else len(y) - y.sum())
    summary = {
        "events": len(y), "adverse_wins": adverse_wins,
        "directional_edge": float(edge.mean()),
        "brier_market": float(market_loss.mean()), "brier_strategy": float(strategy_loss.mean()),
        "brier_improvement": float(improvement.mean()),
    }
    if not complete:
        return {**summary, "passes": False, "calibration_beats_market": False,
                "directional_test_passes": False}
    mass, tail = fair_count_probability(p if side == "no" else 1-p, adverse_wins)
    # Each row is one entire, unique event, enforced by scorecard().
    rng = np.random.default_rng(0)
    draws = []
    for _ in range(50):
        indices = rng.integers(0, len(y), size=(100, len(y)))
        draws.append(np.column_stack((edge[indices].mean(axis=1),
                                      improvement[indices].mean(axis=1))))
    lo, hi = np.quantile(np.concatenate(draws), [.025, .975], axis=0)
    return {
        **summary,
        "fair_probability_exact_count": mass, "fair_lower_tail": tail,
        "edge_event_ci": [float(lo[0]), float(hi[0])],
        "brier_improvement_event_ci": [float(lo[1]), float(hi[1])],
        "calibration_beats_market": bool(lo[1] > 0),
        "directional_test_passes": bool(tail <= .025 and lo[0] > 0),
        "passes": bool(tail <= .025 and lo[0] > 0 and lo[1] > 0),
    }


def scorecard(entries: list[V1Entry], settlements: list[SettlementRecord]):
    by_ticker = {e.ticker: e for e in entries}
    events = {e.event_ticker for e in entries}
    if (len(events) != len(entries) or len(by_ticker) != len(entries) or "" in events
            or any(e.protocol_hash != PROTOCOL_HASH for e in entries)):
        raise ValueError("invalid cohort identity or multiple entries for one event")
    if len({s.ticker for s in settlements}) != len(settlements):
        raise ValueError("duplicate settlement")
    placed = Counter(e.side for e in entries)
    if set(placed) - {"no", "yes"} or any(n > TARGET_PER_ARM for n in placed.values()):
        raise ValueError("unregistered side or excessive enrollment")
    pairs = [(by_ticker[s.ticker], s) for s in settlements]
    complete = len(pairs) == 2 * TARGET_PER_ARM
    arms = {side: arm_statistics([(e,s) for e,s in pairs if e.side == side], side, complete=complete)
            for side in ("no", "yes")}
    net = sum(s.net_pnl for s in settlements)
    passed = complete and all(a["passes"] for a in arms.values()) and net > 0
    return {
        "protocol_sha256": PROTOCOL_HASH,
        "status": ("PASS" if passed else "FAIL") if complete else "INCOMPLETE",
        "inference_assumption": "independent events; one contract ticker per event",
        "target_events_per_arm": TARGET_PER_ARM,
        "counts": {"n_placed": len(entries), "n_resolved": len(settlements),
                   "n_open": len(entries) - len(settlements), "placed_by_side": dict(placed)},
        "arms": arms, "net_pnl": net, "net_pnl_2x_fee": sum(s.net_pnl_2x for s in settlements),
        "success_check": {
            "powered_endpoint_complete": complete,
            "calibration_beats_market": all(a["calibration_beats_market"] for a in arms.values()),
            "directional_test_passes": all(a["directional_test_passes"] for a in arms.values()),
            "net_pnl_positive": net > 0, "PHASE2_SUCCESS": passed,
        },
    }


class ForwardV1(PaperTrader):
    journal_class = V1Journal

    def __init__(self, data_root, client=None):
        # Parent paths append paper/; a separate root protects the frozen journal.
        super().__init__(PaperTraderConfig(output_root=data_root / "paper_v1",
                                          rule=registered_rule(), source="events", max_pages=1),
                         client=client)
        self.excluded = {r["event_ticker"] for r in read_frozen_journal() if r["kind"] == "entry"}
        existing_events = [e.event_ticker for e in self.journal.entries]
        if (len(set(existing_events)) != len(existing_events) or self.excluded.intersection(existing_events)
                or any(e.protocol_hash != PROTOCOL_HASH for e in self.journal.entries)):
            raise ValueError("journal contains a foreign or duplicate event")

    def place(self, *, dry_run=False):
        markets, seen = self._open_markets_from_events()
        markets = [replace(m, yes_price=(m.yes_bid + m.yes_ask)/2) for m in markets
                   if m.event_ticker and 0 < m.yes_bid <= m.yes_ask < 1]
        used = self.excluded.union(e.event_ticker for e in self.journal.entries)
        counts = Counter(e.side for e in self.journal.entries)
        selected = 0
        for order in select_orders(markets, self.cfg.rule):
            if order.event_ticker in used or counts[order.side] >= TARGET_PER_ARM:
                continue
            p = order.implied_prob
            price = order.yes_ask if order.side == "yes" else 1 - order.yes_bid
            q = min(1., p+.03) if order.side == "yes" else max(0., p-.03)
            trade = replace(order, effective_entry_price=price)
            fee_args = {"sp_nasdaq": order.sp_nasdaq}
            entry = V1Entry(**asdict(order_to_journal_entry(trade)),
                            strategy_yes_probability=q,
                            fee_at_entry=fee_dollars(price, order.stake_contracts, **fee_args),
                            doubled_fee_at_entry=fee_dollars(price, order.stake_contracts,
                                                            multiplier=2, **fee_args),
                            size_assumption="10 contracts at quoted side; depth unverified",
                            protocol_hash=PROTOCOL_HASH)
            if not dry_run:
                self.journal.add_entry(entry)
            used.add(order.event_ticker)
            counts[order.side] += 1
            selected += 1
        return {"seen": seen, "selected": selected, "journalled": 0 if dry_run else selected}

    @staticmethod
    def settle(entry, result, settlement_value):
        if settlement_value != float(result.lower() == "yes"):
            raise ValueError("nonbinary settlement value; adjudication required")
        return settle_entry(entry, result, settlement_value,
                            entry_fees=(entry.fee_at_entry, entry.doubled_fee_at_entry))

    def write_scorecard(self):
        card = scorecard(self.journal.entries, self.journal.settlements)
        target = self.cfg.scorecard_json
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(card, indent=2, allow_nan=False) + "\n")
        temp.replace(target)
        return card


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("data"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("place").add_argument("--dry-run", action="store_true")
    sub.add_parser("reconcile")
    sub.add_parser("scorecard")
    args = parser.parse_args(argv)
    cohort = args.output_root / "paper_v1"
    cohort.mkdir(parents=True, exist_ok=True)
    # Load the journal only after acquiring the lock across placement and settlement.
    with (cohort / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        trader = ForwardV1(args.output_root)
        if args.command == "place":
            output = trader.place(dry_run=args.dry_run)
        elif args.command == "reconcile":
            output = trader.reconcile()
        else:
            output = trader.write_scorecard()
    print(json.dumps(output, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
