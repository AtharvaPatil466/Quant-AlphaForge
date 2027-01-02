"""Kalshi cohort supply if v1's registered filters swept ALL open-event pages.

Read-only measurement for the Stage 3 decision memo. It applies the admission
path of ``ForwardV1.place`` in memory: two-sided quote 0 < bid <= ask < 1,
midpoint price, ``select_orders`` with the registered rule (category, close in
(now, now+45d], volume > 0, fade p <= .15 / back p > .85), v0 events excluded,
and one lexically first ticker per event. It journals nothing and never
constructs ForwardV1. Changing the sweep would be a new registration; this only
measures what such a cohort could enrol.

From alphaforge-prediction/:
    python3 -m research.feasibility.all_pages_supply fetch OUT_DIR
    python3 -m research.feasibility.all_pages_supply measure SWEEP [LATER_SWEEP]
    python3 -m research.feasibility.all_pages_supply power

``measure`` also runs forward_v2's admission at the draft rule's per-series cap
(``v2_draft_admission``: events per arm and the fair adverse-probability mix the
v2 power calculation needs; ``v2_new_events`` in a later sweep). See
research/FORWARD_V2_DRAFT.md, "Filing procedure".

``fetch`` keeps only the fields admission needs, in OUT_DIR/sweep_<UTC>.jsonl.gz
plus a .meta.json sidecar with the fetch times. Keep sweeps out of git. A second
sweep hours after the first measures new arrivals; one minutes later does not.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import shutil
import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ingest import schema as S  # noqa: E402
from ingest.kalshi_client import KalshiClient  # noqa: E402
from research.audit_forward_v0 import read_frozen_journal  # noqa: E402
from research.forward_v1 import TARGET_PER_ARM, registered_rule  # noqa: E402  (adds afgauntlet to path)
from research.forward_v2 import admit, load_rule as load_v2_rule  # noqa: E402
from signals.strategy import extract_open_market, select_orders  # noqa: E402
from afgauntlet.binary import binary_mde  # noqa: E402

MARKET_FIELDS = ("ticker", "event_ticker", "yes_bid_dollars", "yes_ask_dollars",
                 "last_price_dollars", "volume_fp", "close_time", "open_time")
MIN_FREE_BYTES = 10 * 1024**3
NS_PER_DAY = 86_400 * 10**9
SWEEP_SPACING_DAYS = 1 / 3          # three placement runs a day
ARMS = (("no", "fade"), ("yes", "back"))
N_MAX = 4000


# ─── fetch ────────────────────────────────────────────────────────────────────

def condense(event: dict) -> dict:
    return {"event_ticker": event.get("event_ticker"), "series_ticker": event.get("series_ticker"),
            "category": event.get("category"),
            "markets": [{k: m.get(k) for k in MARKET_FIELDS} for m in event.get("markets") or []]}


def fetch(out_dir: Path, client=None, *, max_pages: int | None = None,
          min_free_bytes: int = MIN_FREE_BYTES) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    client = client or KalshiClient()
    started = datetime.now(timezone.utc)
    path = out_dir / f"sweep_{started:%Y%m%dT%H%M%SZ}.jsonl.gz"
    cursor, pages, events, complete = None, 0, 0, False
    with gzip.open(path, "wt") as fh:
        while True:
            if shutil.disk_usage(out_dir).free < min_free_bytes:
                raise SystemExit(f"aborted after {pages} pages: under {min_free_bytes / 1024**3:.0f} GB free")
            batch, cursor = client.get_events_page(status="open", limit=200, cursor=cursor,
                                                   with_nested_markets=True)
            for event in batch:
                fh.write(json.dumps({"page": pages, "event": condense(event)}) + "\n")
            pages, events = pages + 1, events + len(batch)
            complete = not cursor or not batch
            if complete or (max_pages is not None and pages >= max_pages):
                break
    meta = {"started_utc": started.isoformat(), "finished_utc": datetime.now(timezone.utc).isoformat(),
            "pages": pages, "events": events, "complete": complete}
    _meta_path(path).write_text(json.dumps(meta, indent=2) + "\n")
    return path


def _meta_path(sweep: Path) -> Path:
    return sweep.with_name(sweep.name.replace(".jsonl.gz", ".meta.json"))


def load(sweep: Path) -> tuple[dict, list[dict]]:
    meta = json.loads(_meta_path(sweep).read_text())
    with gzip.open(sweep, "rt") as fh:
        return meta, [json.loads(line) for line in fh]


# ─── admission (ForwardV1.place, without the 1,500 cap) ──────────────────────

def eligible(rows: list[dict], now_ns: int, rule) -> list:
    """Every qualifying order, siblings included, before the one-per-event rule."""
    markets = []
    for row in rows:
        event = row["event"]
        for market in event["markets"]:
            om = extract_open_market(market, str(event.get("series_ticker") or ""),
                                     str(event.get("category") or ""))
            if om is not None:
                markets.append(om)
    markets = [replace(m, yes_price=(m.yes_bid + m.yes_ask) / 2) for m in markets
               if m.event_ticker and 0 < m.yes_bid <= m.yes_ask < 1]
    return select_orders(markets, rule, now_ns=now_ns)


def admitted(rows: list[dict], now_ns: int, rule, excluded: set[str]) -> list:
    used, out = set(excluded), []
    for order in eligible(rows, now_ns, rule):
        if order.event_ticker not in used:
            used.add(order.event_ticker)
            out.append(order)
    return out


def describe(orders: list, rows: list[dict], now_ns: int, cap_days: float) -> dict:
    opened = {m["ticker"]: S.iso_to_ns(m.get("open_time")) for r in rows for m in r["event"]["markets"]}
    out = {}
    for side, arm in ARMS:
        arm_orders = [o for o in orders if o.side == side]
        # Window entry: the later of market open and close minus the 45-day cap.
        starts = [max(opened.get(o.ticker, 0), o.close_time - int(cap_days * NS_PER_DAY)) for o in arm_orders]
        spans = [(o.close_time - s) / NS_PER_DAY for o, s in zip(arm_orders, starts)]
        ages = [(now_ns - s) / NS_PER_DAY for s in starts]
        to_close = [(o.close_time - now_ns) / NS_PER_DAY for o in arm_orders]
        series = Counter(o.series_ticker for o in arm_orders)
        out[arm] = {
            "events": len(arm_orders),
            "categories": dict(Counter(o.category for o in arm_orders).most_common()),
            "distinct_series": len(series), "top_series": series.most_common(5),
            "median_midpoint": median(o.implied_prob for o in arm_orders) if arm_orders else None,
            "median_days_to_close": median(to_close) if to_close else None,
            "share_closing_within_7d": (sum(d <= 7 for d in to_close) / len(to_close)) if to_close else None,
            # Still-open events only, so these undercount: closed entrants are gone.
            "entered_window_last": {f"{d}d": sum(a <= d for a in ages) for d in (1, 7, 30)},
            # Model, not measurement: stationary flow, qualification held over the
            # whole window, a sweep every 8 h catches spans shorter than 8 h pro rata.
            "steady_state_admissions_per_day": sum(1 / max(s, SWEEP_SPACING_DAYS) for s in spans),
        }
    return out


def adverse_histogram(orders: list, side: str) -> dict[str, int]:
    """Fair adverse-outcome probability (p for a fade, 1 - p for a back) on the half-cent grid.

    This is the price mix the v2 power calculation needs
    (alphaforge-gauntlet/power/run_v2_dependence_power.py, exact_power / required_n).
    """
    probs = Counter(round(o.implied_prob if side == "no" else 1 - o.implied_prob, 3)
                    for o in orders if o.side == side)
    return {f"{p:.3f}": n for p, n in sorted(probs.items())}


def _sweep_time_ns(meta: dict) -> int:
    return S.iso_to_ns(meta["finished_utc"])


def eta_days(initial: int, per_day: float, target: int = TARGET_PER_ARM) -> float:
    if initial >= target:
        return 0.0
    return math.inf if per_day <= 0 else (target - initial) / per_day


def measure(first: Path, later: Path | None = None) -> dict:
    rule, excluded = registered_rule(), {r["event_ticker"] for r in read_frozen_journal() if r["kind"] == "entry"}
    meta, rows = load(first)
    now_ns = _sweep_time_ns(meta)
    orders = admitted(rows, now_ns, rule, excluded)
    first_page = admitted([r for r in rows if r["page"] == 0], now_ns, rule, excluded)
    arms = describe(orders, rows, now_ns, rule.max_days_to_close)
    result = {"sweep": meta, "v0_events_excluded": len(excluded),
              "first_page": dict(Counter(dict(ARMS)[o.side] for o in first_page)),
              "all_pages": {arm: arms[arm]["events"] for _, arm in ARMS}, "arms": arms}
    rates = {arm: {"steady_state_model": arms[arm]["steady_state_admissions_per_day"]} for _, arm in ARMS}
    # forward_v2's own admission at the draft rule's per-series cap, with no arm
    # target, so it measures supply rather than the stop.
    _, v2_params = load_v2_rule()
    v2_supply = replace(v2_params, target_per_arm=10**9)
    v2_first, _ = admit(eligible(rows, now_ns, rule), [], excluded, v2_supply)
    result["v2_draft_admission"] = {
        "max_events_per_series_per_arm": v2_params.max_events_per_series_per_arm,
        **{arm: {"events": sum(o.side == side for o in v2_first),
                 "adverse_probability_histogram": adverse_histogram(v2_first, side)} for side, arm in ARMS}}
    if later is not None:
        meta2, rows2 = load(later)
        elapsed = (_sweep_time_ns(meta2) - now_ns) / NS_PER_DAY
        new = admitted(rows2, _sweep_time_ns(meta2), rule, excluded | {o.event_ticker for o in orders})
        result["later_sweep"] = {"sweep": meta2, "elapsed_days": elapsed,
                                 "new_events": dict(Counter(dict(ARMS)[o.side] for o in new))}
        # Under the series cap only events from series not yet used in that arm count.
        v2_new, _ = admit(eligible(rows2, _sweep_time_ns(meta2), rule), v2_first, excluded, v2_supply)
        result["later_sweep"]["v2_new_events"] = dict(Counter(dict(ARMS)[o.side] for o in v2_new))
        for side, arm in ARMS:
            rates[arm]["two_sweep_measured"] = sum(o.side == side for o in new) / elapsed
            rates[arm]["v2_two_sweep_measured"] = sum(o.side == side for o in v2_new) / elapsed
        result["v2_eta_days_to_draft_target"] = {
            arm: eta_days(result["v2_draft_admission"][arm]["events"], rates[arm]["v2_two_sweep_measured"],
                          target=v2_params.target_per_arm) for _, arm in ARMS}
    result["eta_days_to_target"] = {
        arm: {name: eta_days(arms[arm]["events"], r) for name, r in rates[arm].items()} for _, arm in ARMS}
    result["admissions_per_day"] = rates
    return result


# ─── power for one arm (registered design numbers) ───────────────────────────

_LOG_FACTORIAL = np.array([math.lgamma(i + 1) for i in range(N_MAX + 1)])


def exact_binomial_test(n: int, p0: float, p1: float, alpha: float = .025) -> tuple[int, float, float]:
    """Largest count k with P(X <= k | p0) <= alpha; returns (k, size, power at p1)."""
    k = np.arange(n + 1)
    log_choose = _LOG_FACTORIAL[n] - _LOG_FACTORIAL[k] - _LOG_FACTORIAL[n - k]

    def cdf(p):
        return np.cumsum(np.exp(log_choose + k * math.log(p) + (n - k) * math.log1p(-p)))

    null = cdf(p0)
    crit = int(np.searchsorted(null, alpha, side="right")) - 1
    return (crit, 0.0, 0.0) if crit < 0 else (crit, float(null[crit]), float(cdf(p1)[crit]))


def required_n(p0: float, p1: float, level: float, alpha: float = .025) -> dict:
    powers = np.array([exact_binomial_test(n, p0, p1, alpha)[2] for n in range(1, N_MAX + 1)])
    ok = powers >= level
    below = np.flatnonzero(~ok)
    return {"first_n": int(np.argmax(ok)) + 1,
            # Exact binomial power saw-tooths; past this N it never drops below `level`.
            "stays_above_from_n": int(below[-1]) + 2 if below.size else 1}


def power_table() -> dict:
    out = {}
    for p0, p1 in ((.15, .12), (.10, .07)):
        crit, size, power = exact_binomial_test(TARGET_PER_ARM, p0, p1)
        out[f"{p0:g}_vs_{p1:g}"] = {
            f"n_{TARGET_PER_ARM}": {"critical_count": crit, "size": size, "power": power},
            **{f"power_{level:g}": {**required_n(p0, p1, level),
                                    "binary_mde_normal": binary_mde(p1 - p0, p0, power=level, alpha=.05)}
               for level in (.8, .9)}}
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("out_dir", type=Path)
    f.add_argument("--max-pages", type=int)
    m = sub.add_parser("measure")
    m.add_argument("sweep", type=Path)
    m.add_argument("later_sweep", type=Path, nargs="?")
    sub.add_parser("power")
    args = parser.parse_args(argv)
    if args.command == "fetch":
        output = {"sweep": str(fetch(args.out_dir, max_pages=args.max_pages))}
    elif args.command == "measure":
        output = measure(args.sweep, args.later_sweep)
    else:
        output = power_table()
    print(json.dumps(output, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
