"""Kalshi forward cohort v2: all-pages sweep with a per-series cap. DRAFT, not registered.

Parameters are in forward_v2_rule.json (status "DRAFT - not registered").
``place`` refuses with exit status 2 while PROTOCOL, PROTOCOL_HASH or RULE_HASH
below is None, while either file differs from its hash, or while the rule status
starts with DRAFT. ``place --dry-run`` runs the sweep and admission, prints what
would be admitted and writes nothing; it is allowed while unregistered.
``reconcile`` and ``scorecard`` work on an empty journal in any state; a journal
holding entries requires an intact registration.

Reused from v1: the entry record and strict journal (V1Entry, V1Journal), the
settlement accounting (ForwardV1.settle: fees as booked at entry, nonbinary
values refused) and the per-arm independent-events test and bootstrap intervals
(arm_statistics). The primary directional test is afgauntlet's
series_capped_win_test at the rule's per-series cap; with a cap of 1 it stays
exact however correlated events inside a series are
(alphaforge-gauntlet/power/out/v2_dependence_power_2027-01-02.md).
Reused from the v0 appendix: the reconcile loop and its failure handling.

From alphaforge-prediction/:
    python3 -m research.forward_v2 [--output-root data] place [--dry-run]
    python3 -m research.forward_v2 [--output-root data] reconcile
    python3 -m research.forward_v2 [--output-root data] scorecard

Journal: <output-root>/forward_v2/journal.jsonl; scorecard: scorecard.json next
to it. Exit status 0 on success; 1 when a sweep or reconcile pass stopped
("stopped" in the output: rate_limited, unreachable, all_failed, incomplete);
2 when forward v2 is not registered.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

from ingest.kalshi_client import KalshiAPIError, KalshiClient
from research.audit_forward_v0 import read_frozen_journal
from research.forward_v1 import ForwardV1, V1Entry, V1Journal, arm_statistics
from research.paper_trader import SettlementRecord, order_to_journal_entry  # adds afgauntlet to sys.path
from research.v0_appendix import exclusive_lock, fatal_stop, settle_resolved
from signals.strategy import OpenMarket, PaperOrder, RuleSpec, extract_open_market, fee_dollars, select_orders
from afgauntlet.binary import max_event_share, series_capped_win_test

# Registration sets all three. None means forward v2 is not registered.
PROTOCOL: Path | None = None
PROTOCOL_HASH: str | None = None
RULE_FILE = Path(__file__).with_name("forward_v2_rule.json")
RULE_HASH: str | None = None

COHORT_DIR = "forward_v2"
TIE_BREAK = "first_lexical_ticker"
FORECAST_SHIFT = .03  # v1's forecast: q = max(0, p - .03) for a fade, min(1, p + .03) for a back
SIZE_ASSUMPTION = "10 contracts at quoted side; depth unverified"
SIDES = ("no", "yes")
ALPHA = .025  # one-sided, per arm, as v1

log = logging.getLogger("prediction.forward_v2")


class NotRegistered(Exception):
    """Placement, or any command on a journal with entries, needs an intact registration."""


@dataclass(frozen=True)
class CohortParams:
    status: str
    target_per_arm: int
    max_events_per_series_per_arm: int
    sweep_all_pages: bool
    page_size: int
    sweeps_per_day: int
    sibling_tie_break: str

    def __post_init__(self) -> None:
        sizes = (self.target_per_arm, self.max_events_per_series_per_arm, self.page_size, self.sweeps_per_day)
        if not all(type(n) is int and n > 0 for n in sizes):
            raise ValueError("target, series cap, page size and sweeps per day must be positive integers")
        if self.sweep_all_pages is not True or self.sibling_tie_break != TIE_BREAK:
            raise ValueError(f"only sweep_all_pages=true and sibling_tie_break={TIE_BREAK!r} are implemented")


def load_rule() -> tuple[RuleSpec, CohortParams]:
    raw = json.loads(RULE_FILE.read_text())
    return RuleSpec.from_dict(raw), CohortParams(**{f.name: raw[f.name] for f in fields(CohortParams)})


def registration_problem() -> str | None:
    """Why forward v2 counts as unregistered, or None when it is registered and intact."""
    if PROTOCOL is None or PROTOCOL_HASH is None or RULE_HASH is None:
        return "PROTOCOL, PROTOCOL_HASH or RULE_HASH is None"
    for path, digest in ((PROTOCOL, PROTOCOL_HASH), (RULE_FILE, RULE_HASH)):
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return f"{path.name} does not match its recorded SHA-256"
    status = load_rule()[1].status
    return f"rule status is {status!r}" if status.startswith("DRAFT") else None


def sweep(client: KalshiClient, page_size: int) -> tuple[list[OpenMarket], dict[str, Any]]:
    """Every page of open events with nested markets. A sweep that fails on any page returns no markets."""
    markets, cursor, pages, seen = [], None, 0, 0
    while True:
        try:
            events, cursor = client.get_events_page(status="open", limit=page_size, cursor=cursor,
                                                    with_nested_markets=True)
        except KalshiAPIError as error:
            stopped = fatal_stop(error) or ("incomplete" if pages else "all_failed")
            log.error("sweep stopped after %d pages (%s): %s", pages, stopped, error)
            return [], {"pages": pages, "markets_seen": seen, "stopped": stopped}
        pages += 1
        for event in events:
            series, category = str(event.get("series_ticker") or ""), str(event.get("category") or "")
            for market in event.get("markets") or []:
                seen += 1
                if (open_market := extract_open_market(market, series, category)) is not None:
                    markets.append(open_market)
        if not cursor or not events:
            return markets, {"pages": pages, "markets_seen": seen, "stopped": None}


def admit(orders: list[PaperOrder], entries: list[V1Entry], excluded: set[str],
          params: CohortParams) -> tuple[list[PaperOrder], Counter]:
    """The orders admitted in lexical ticker order (the sibling tie-break), and skips by reason.

    An order is skipped when its event is used (a v0 event, journalled, or admitted
    earlier in this pass), its arm holds target_per_arm events, or its series holds
    max_events_per_series_per_arm events in that arm. A skipped order does not use
    its event, so a later sibling may still take it.
    """
    used = excluded | {e.event_ticker for e in entries}
    arms = Counter(e.side for e in entries)
    series = Counter((e.side, e.series_ticker) for e in entries)
    admitted, skipped = [], Counter()
    for order in sorted(orders, key=lambda o: o.ticker):
        key = (order.side, order.series_ticker)
        reason = ("event_used" if order.event_ticker in used
                  else "arm_full" if arms[order.side] >= params.target_per_arm
                  else "series_cap" if series[key] >= params.max_events_per_series_per_arm
                  else None)
        if reason:
            skipped[reason] += 1
            continue
        used.add(order.event_ticker)
        arms[order.side] += 1
        series[key] += 1
        admitted.append(order)
    return admitted, skipped


def to_entry(order: PaperOrder) -> V1Entry:
    """v1's entry: buy YES at the ask or NO at 1 - bid, fee on that price, shifted forecast q."""
    p = order.implied_prob
    price = order.yes_ask if order.side == "yes" else 1 - order.yes_bid
    q = min(1., p + FORECAST_SHIFT) if order.side == "yes" else max(0., p - FORECAST_SHIFT)

    def fee(multiplier: float) -> float:
        return fee_dollars(price, order.stake_contracts, sp_nasdaq=order.sp_nasdaq, multiplier=multiplier)

    return V1Entry(**asdict(order_to_journal_entry(replace(order, effective_entry_price=price))),
                   strategy_yes_probability=q, fee_at_entry=fee(1.), doubled_fee_at_entry=fee(2.),
                   size_assumption=SIZE_ASSUMPTION, protocol_hash=PROTOCOL_HASH)


def _arm(side: str, entries: list[V1Entry], pairs: list, complete: bool) -> dict[str, Any]:
    series = [e.series_ticker for e in entries if e.side == side]
    resolved = [(e, s) for e, s in pairs if e.side == side]
    top, share = max_event_share(series) if series else (None, None)
    return {"placed": len(series), "settled": len(resolved), "open": len(series) - len(resolved),
            "distinct_series": len(set(series)), "max_series_share": {"series": top, "share": share},
            "independent_events_test": arm_statistics(resolved, side, complete=complete)}


def _series_test(side: str, entries: list[V1Entry], settled: dict[str, SettlementRecord],
                 cap: int) -> dict[str, Any]:
    """afgauntlet's exact series-capped test on one arm's settled events, in enrollment order.

    Adverse outcome as in v1's arm_statistics: YES for a fade (fair p), NO for a back (fair 1 - p).
    """
    rows = [(e, settled[e.ticker]) for e in entries if e.side == side and e.ticker in settled]
    fade = side == "no"
    result = series_capped_win_test([e.implied_prob if fade else 1 - e.implied_prob for e, _ in rows],
                                    [s.outcome_yes if fade else 1 - s.outcome_yes for _, s in rows],
                                    [e.series_ticker for e, _ in rows], cap=cap)
    return {**result, "cap": cap, "passes": result["p_value"] <= ALPHA}


def scorecard(entries: list[V1Entry], settlements: list[SettlementRecord],
              params: CohortParams) -> dict[str, Any]:
    target, cap = params.target_per_arm, params.max_events_per_series_per_arm
    by_ticker = {e.ticker: e for e in entries}
    events = {e.event_ticker for e in entries}
    if (len(events) != len(entries) or len(by_ticker) != len(entries) or "" in events
            or any(e.protocol_hash != PROTOCOL_HASH for e in entries)):
        raise ValueError("invalid cohort identity or multiple entries for one event")
    settled = {s.ticker for s in settlements}
    if len(settled) != len(settlements) or not settled <= by_ticker.keys():
        raise ValueError("duplicate or orphan settlement")
    placed = Counter(e.side for e in entries)
    per_series = Counter((e.side, e.series_ticker) for e in entries)
    if (set(placed) - set(SIDES) or max(placed.values(), default=0) > target
            or max(per_series.values(), default=0) > cap):
        raise ValueError("unregistered side, arm over its target or series over its cap")
    pairs = [(by_ticker[s.ticker], s) for s in settlements]
    complete = len(pairs) == 2 * target
    arms = {side: _arm(side, entries, pairs, complete) for side in SIDES}

    # Series-level test, the primary directional test. Computed only at the
    # complete endpoint, like v1's tail: no p-values while accumulating.
    settled_by_ticker = {s.ticker: s for s in settlements}
    series_level_test = ({side: _series_test(side, entries, settled_by_ticker, cap) for side in SIDES}
                         if complete else None)
    series_passes = bool(series_level_test) and all(t["passes"] for t in series_level_test.values())

    net = sum(s.net_pnl for s in settlements)
    independent = all(a["independent_events_test"]["passes"] for a in arms.values())
    passed = bool(complete and series_passes and independent and net > 0)
    status = "INCOMPLETE" if not complete else "PASS" if passed else "FAIL"
    return {
        "protocol_sha256": PROTOCOL_HASH, "rule_status": params.status, "status": status,
        "inference_assumption": ("different series independent; at most max_events_per_series_per_arm "
                                 "events per series per arm (exact only at 1); one contract ticker per event"),
        "target_events_per_arm": target, "max_events_per_series_per_arm": cap,
        "counts": {"placed": len(entries), "settled": len(pairs), "open": len(entries) - len(pairs),
                   "distinct_series": len({e.series_ticker for e in entries})},
        "arms": arms, "series_level_test": series_level_test,
        "net_pnl": net, "net_pnl_2x_fee": sum(s.net_pnl_2x for s in settlements),
        "success_check": {"complete": complete, "independent_events_test_passes": independent,
                          "series_level_test_passes": series_passes,
                          "net_pnl_positive": net > 0, "PHASE2_SUCCESS": passed},
    }


class ForwardV2:
    settle = staticmethod(ForwardV1.settle)

    def __init__(self, output_root: Path, client: KalshiClient | None = None):
        self.root = output_root / COHORT_DIR
        self.rule, self.params = load_rule()
        self.client = client or KalshiClient()
        self.journal = V1Journal(self.root / "journal.jsonl")
        self.excluded = {r["event_ticker"] for r in read_frozen_journal() if r["kind"] == "entry"}
        entries = self.journal.entries
        if entries and (problem := registration_problem()):
            raise NotRegistered(f"{problem}; the journal holds {len(entries)} entries")
        events = [e.event_ticker for e in entries]
        if (len(set(events)) != len(events) or self.excluded.intersection(events)
                or any(e.protocol_hash != PROTOCOL_HASH for e in entries)):
            raise ValueError("journal contains a foreign or duplicate event")

    def place(self, *, dry_run: bool = False) -> dict[str, Any]:
        problem = registration_problem()
        if problem and not dry_run:
            raise NotRegistered(problem)
        markets, swept = sweep(self.client, self.params.page_size)
        quoted = [replace(m, yes_price=(m.yes_bid + m.yes_ask) / 2) for m in markets
                  if m.event_ticker and 0 < m.yes_bid <= m.yes_ask < 1]
        orders = select_orders(quoted, self.rule)
        before = Counter(e.side for e in self.journal.entries)
        admitted, skipped = admit(orders, self.journal.entries, self.excluded, self.params)
        if not dry_run:
            for order in admitted:
                self.journal.add_entry(to_entry(order))
        arms = Counter(o.side for o in admitted)
        by_series = {side: dict(Counter(o.series_ticker for o in admitted if o.side == side).most_common())
                     for side in SIDES}
        return {
            "dry_run": dry_run, "registered": problem is None, "registration_problem": problem,
            **swept, "eligible_orders": len(orders),
            "admitted": {side: arms[side] for side in SIDES},
            "admitted_by_series": by_series,
            "distinct_series": {**{side: len(by_series[side]) for side in SIDES},
                                "all": len({o.series_ticker for o in admitted})},
            "skipped": dict(skipped),
            "cohort_after": {side: before[side] + arms[side] for side in SIDES},
            "target_per_arm": self.params.target_per_arm,
            "journalled": 0 if dry_run else len(admitted),
        }

    def reconcile(self) -> dict[str, Any]:
        entries = {e.ticker: e for e in self.journal.entries}
        counts = settle_resolved(self.journal, entries, self.client, self.settle, False)
        card = self.write_scorecard()
        return {**counts, "settled_total": card["counts"]["settled"], "status": card["status"]}

    def write_scorecard(self) -> dict[str, Any]:
        problem = registration_problem()
        card = {"registered": problem is None, "registration_problem": problem,
                **scorecard(self.journal.entries, self.journal.settlements, self.params)}
        target = self.root / "scorecard.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(card, indent=2, allow_nan=False) + "\n")
        temp.replace(target)
        return card


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-root", type=Path, default=Path("data"),
                        help="Root holding forward_v2/ (default: ./data)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("place").add_argument("--dry-run", action="store_true",
                                         help="Sweep and admit, print the result, write nothing.")
    sub.add_parser("reconcile")
    sub.add_parser("scorecard")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    dry_run = args.command == "place" and args.dry_run
    try:
        # A dry run writes nothing, so it creates no directory or lock file.
        with exclusive_lock(args.output_root / COHORT_DIR, dry_run):
            trader = ForwardV2(args.output_root)
            if args.command == "place":
                output = trader.place(dry_run=dry_run)
            elif args.command == "reconcile":
                output = trader.reconcile()
            else:
                output = trader.write_scorecard()
    except NotRegistered as error:
        print(f"forward v2 is not registered: {error}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2, allow_nan=False))
    return 1 if output.get("stopped") else 0


if __name__ == "__main__":
    raise SystemExit(main())
