"""The all-pages supply measurement must admit exactly what ForwardV1.place admits."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from research.feasibility import all_pages_supply as aps
from research.forward_v1 import ForwardV1

NOW = datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def mkt(ticker, event, bid, ask, days=10, volume="100"):
    return {"ticker": ticker, "event_ticker": event, "yes_bid_dollars": str(bid),
            "yes_ask_dollars": str(ask), "last_price_dollars": "0.5", "volume_fp": volume,
            "close_time": iso(NOW + timedelta(days=days)), "open_time": iso(NOW - timedelta(days=2)),
            "rules_primary": "dropped by condense"}


def event(ticker, category, *markets):
    return {"event_ticker": ticker, "series_ticker": "S", "category": category, "markets": list(markets)}


PAGE = [
    event("EV-L", "Economics", mkt("B", "EV-L", .10, .14), mkt("A", "EV-L", .08, .12)),
    event("EV-F", "Sports", mkt("C", "EV-F", .88, .92)),
    event("EV-zero", "Economics", mkt("D", "EV-zero", 0, .02)),
    event("EV-cross", "Economics", mkt("F", "EV-cross", .12, .10)),
    event("EV-far", "Economics", mkt("G", "EV-far", .05, .07, days=60)),
    event("EV-mve", "Exotics", mkt("H", "EV-mve", .05, .07)),
    event("EV-novol", "Economics", mkt("I", "EV-novol", .05, .07, volume="0")),
    event("EV-mid", "Economics", mkt("J", "EV-mid", .40, .50)),
]


class FakeClient:
    def __init__(self, pages):
        self.pages = pages

    def get_events_page(self, status, limit, cursor, with_nested_markets):
        i = int(cursor or 0)
        return self.pages[i], (str(i + 1) if i + 1 < len(self.pages) else None)

    def iter_open_events(self, limit, max_pages, status, with_nested_markets):
        for e in self.pages[0]:
            yield e, None


def sweep(path, pages, shift_days=0.0):
    out = aps.fetch(path, FakeClient(pages), min_free_bytes=0)
    meta_path = aps._meta_path(out)
    meta = json.loads(meta_path.read_text())
    meta["finished_utc"] = (NOW + timedelta(days=shift_days)).isoformat()
    meta_path.write_text(json.dumps(meta))
    return out


def test_admission_matches_forward_v1_place(tmp_path):
    trader = ForwardV1(tmp_path, client=FakeClient([PAGE]))
    trader.place()
    expected = {(e.event_ticker, e.ticker, e.side) for e in trader.journal.entries}
    meta, rows = aps.load(sweep(tmp_path / "s", [PAGE]))
    got = aps.admitted(rows, aps._sweep_time_ns(meta), aps.registered_rule(), set())
    assert {(o.event_ticker, o.ticker, o.side) for o in got} == expected == {
        ("EV-L", "A", "no"), ("EV-F", "C", "yes")}


def test_fetch_condenses_every_page_and_guards_disk(tmp_path):
    meta, rows = aps.load(aps.fetch(tmp_path, FakeClient([PAGE[:3], PAGE[3:]]), min_free_bytes=0))
    assert (meta["pages"], meta["events"], meta["complete"]) == (2, len(PAGE), True)
    assert {r["page"] for r in rows} == {0, 1}
    assert set(rows[0]["event"]["markets"][0]) == set(aps.MARKET_FIELDS)
    with pytest.raises(SystemExit, match="GB free"):
        aps.fetch(tmp_path / "x", FakeClient([PAGE]), min_free_bytes=10**30)


def test_measure_first_page_all_pages_and_new_arrivals(tmp_path):
    first = sweep(tmp_path / "a", [PAGE[:1], PAGE[1:]])
    extra = event("EV-new", "Sports", mkt("K", "EV-new", .90, .94))
    later = sweep(tmp_path / "b", [PAGE + [extra]], shift_days=0.5)
    r = aps.measure(first, later)
    assert r["first_page"] == {"fade": 1}
    assert r["all_pages"] == {"fade": 1, "back": 1}
    assert r["later_sweep"]["new_events"] == {"back": 1}
    assert r["admissions_per_day"]["back"]["two_sweep_measured"] == pytest.approx(2.0)
    assert r["eta_days_to_target"]["back"]["two_sweep_measured"] == pytest.approx(1499 / 2)
    # Opened 2 days ago, closes in 10: a 12-day window, so 1/12 admissions a day.
    assert r["admissions_per_day"]["fade"]["steady_state_model"] == pytest.approx(1 / 12, rel=1e-3)
    assert r["arms"]["fade"]["entered_window_last"] == {"1d": 0, "7d": 1, "30d": 1}


def test_measure_reports_v2_admission_at_the_draft_series_cap(tmp_path):
    # Every test event is in series "S". At one event per series per arm, S gives
    # one fade (A, midpoint .10) and one back (C, midpoint .90, adverse NO .10);
    # the later sweep's new back event is also in S, so it adds nothing under v2
    # although it counts as a v1-style arrival.
    first = sweep(tmp_path / "a", [PAGE])
    extra = event("EV-new", "Sports", mkt("K", "EV-new", .90, .94))
    r = aps.measure(first, sweep(tmp_path / "b", [PAGE + [extra]], shift_days=0.5))
    v2 = r["v2_draft_admission"]
    assert v2["max_events_per_series_per_arm"] == 1
    assert (v2["fade"], v2["back"]) == ({"events": 1, "adverse_probability_histogram": {"0.100": 1}},
                                        {"events": 1, "adverse_probability_histogram": {"0.100": 1}})
    assert (r["later_sweep"]["new_events"], r["later_sweep"]["v2_new_events"]) == ({"back": 1}, {})
    assert r["admissions_per_day"]["back"]["v2_two_sweep_measured"] == 0
    assert r["v2_eta_days_to_draft_target"] == {"fade": float("inf"), "back": float("inf")}


def test_exact_power_matches_registration():
    assert aps.exact_binomial_test(1500, .15, .12) == pytest.approx((197, .021944448225, .91646147431))
    assert aps.eta_days(1600, 0.0) == 0.0
