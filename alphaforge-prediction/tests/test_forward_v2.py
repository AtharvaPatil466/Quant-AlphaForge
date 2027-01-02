"""Forward v2 harness: fake Kalshi session, no network."""
import hashlib
import json
import time
from dataclasses import replace
from datetime import datetime, timezone

import pytest

import research.forward_v2 as v2
from ingest.kalshi_client import KalshiClient, KalshiClientConfig
from research.forward_v1 import registered_rule
from tests.conftest import FakeResponse, FakeSession


def _close(days):
    return datetime.fromtimestamp(time.time() + days * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mkt(ticker, event, bid, ask, days=10):
    return {"ticker": ticker, "event_ticker": event, "yes_bid_dollars": f"{bid:.4f}",
            "yes_ask_dollars": f"{ask:.4f}", "last_price_dollars": "0.5000", "volume_fp": "100.00",
            "close_time": _close(days)}


def ev(series, *markets, category="Economics"):
    return {"event_ticker": markets[0]["event_ticker"], "series_ticker": series,
            "category": category, "markets": list(markets)}


def fade(ticker, series, event=None, days=10, category="Economics"):
    return ev(series, mkt(ticker, event or f"EV-{ticker}", .08, .12, days), category=category)


def back(ticker, series, event=None):
    return ev(series, mkt(ticker, event or f"EV-{ticker}", .88, .92))


def client(pages=(), markets=None, fail=None, market_status=404):
    """KalshiClient over a FakeSession. /events serves ``pages`` by cursor; ``fail``
    maps a page index to an HTTP status. /markets/<ticker> serves ``markets``."""
    pages, markets, fail = list(pages), markets or {}, fail or {}

    def router(url, params):
        if url.endswith("/events"):
            page = int(params.get("cursor") or 0)
            if page in fail:
                return FakeResponse(fail[page], _json={"error": {"message": "refused"}})
            cursor = str(page + 1) if page + 1 < len(pages) else ""
            return FakeResponse(200, _json={"events": pages[page] if pages else [], "cursor": cursor})
        ticker = url.rsplit("/", 1)[-1]
        if ticker in markets:
            return FakeResponse(200, _json={"market": {"ticker": ticker, **markets[ticker]}})
        return FakeResponse(market_status, _json={"error": {"message": "refused"}})

    return KalshiClient(KalshiClientConfig(rate_limit_seconds=0.0, max_attempts=1),
                        session=FakeSession(router=router))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def register(tmp_path, monkeypatch):
    """Register a temporary copy of the rule file (with overrides) and a test protocol."""
    def _register(**overrides):
        rule = tmp_path / "rule.json"
        rule.write_text(json.dumps({**json.loads(v2.RULE_FILE.read_text()),
                                    "status": "REGISTERED (test)", **overrides}))
        protocol = tmp_path / "protocol.md"
        protocol.write_text("test protocol\n")
        for name, value in (("RULE_FILE", rule), ("RULE_HASH", _sha(rule)),
                            ("PROTOCOL", protocol), ("PROTOCOL_HASH", _sha(protocol))):
            monkeypatch.setattr(v2, name, value)
        return rule, protocol
    return _register


def _run(monkeypatch, capsys, root, *argv, fake=None):
    if fake is not None:
        monkeypatch.setattr(v2, "KalshiClient", lambda: fake)
    code = v2.main(["--output-root", str(root), *argv])
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if captured.out else None), captured.err


def _journal(root):
    path = root / "forward_v2" / "journal.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_rule_copies_v1_admission_filters_and_is_a_draft():
    rule, params = v2.load_rule()
    assert replace(rule, name="") == replace(registered_rule(), name="")
    assert params == v2.CohortParams("DRAFT - not registered", 869, 1, True, 200, 3, "first_lexical_ticker")
    assert v2.PROTOCOL_HASH is None and v2.registration_problem()
    for bad in ({"target_per_arm": 0}, {"sweep_all_pages": False}, {"sibling_tie_break": "random"},
                {"max_events_per_series_per_arm": 2.5}):
        with pytest.raises(ValueError):
            replace(params, **bad)


def test_unregistered_place_refuses_with_status_2_and_never_fetches(tmp_path, monkeypatch, capsys):
    fake = client([[fade("A", "S")]])
    code, out, err = _run(monkeypatch, capsys, tmp_path, "place", fake=fake)
    assert (code, out) == (2, None)
    assert "forward v2 is not registered" in err
    assert fake.session.calls == []
    assert _journal(tmp_path) == []


def test_unregistered_reconcile_and_scorecard_work_on_an_empty_journal(tmp_path, monkeypatch, capsys):
    fake = client()
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=fake)
    assert code == 0 and out["stopped"] is None and out["settled_total"] == 0
    code, card, _ = _run(monkeypatch, capsys, tmp_path, "scorecard")
    assert code == 0
    assert (card["registered"], card["status"], card["counts"]["placed"]) == (False, "INCOMPLETE", 0)
    assert card["arms"]["no"]["max_series_share"] == {"series": None, "share": None}
    assert fake.session.calls == []


def test_registration_requires_matching_files_and_a_non_draft_status(register):
    rule, protocol = register()
    assert v2.registration_problem() is None
    protocol.write_text("edited\n")
    assert "protocol.md does not match" in v2.registration_problem()
    protocol.write_text("test protocol\n")
    rule.write_text(rule.read_text() + " ")
    assert "rule.json does not match" in v2.registration_problem()
    register(status="DRAFT - still")
    assert "rule status" in v2.registration_problem()


def test_dry_run_reports_admissions_and_writes_nothing_while_unregistered(tmp_path, monkeypatch, capsys):
    pages = [
        [ev("S1", mkt("E1-B", "E1", .10, .14), mkt("E1-A", "E1", .08, .12)),   # siblings: E1-A wins
         fade("E2", "S1"), fade("E3", "S1"), fade("E4", "S1")],                # E2-E4 over the S1 cap of 1
        [back("F1", "S2"),
         fade("X1", "S3", category="Exotics"),                                  # MVE category
         fade("X2", "S3", days=60),                                             # closes after 45 days
         ev("S3", mkt("X3", "EV-X3", 0, .02)),                                  # one-sided quote
         ev("S3", mkt("X4", "", .08, .12))],                                    # no event ID
    ]
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "place", "--dry-run", fake=client(pages))
    assert code == 0
    assert (out["dry_run"], out["registered"], out["pages"], out["stopped"]) == (True, False, 2, None)
    assert out["admitted"] == {"no": 1, "yes": 1}
    assert out["admitted_by_series"] == {"no": {"S1": 1}, "yes": {"S2": 1}}
    assert out["distinct_series"] == {"no": 1, "yes": 1, "all": 2}
    assert out["skipped"] == {"event_used": 1, "series_cap": 3}
    assert (out["cohort_after"], out["journalled"]) == ({"no": 1, "yes": 1}, 0)
    assert list(tmp_path.iterdir()) == []


def _place(monkeypatch, capsys, root, pages):
    code, out, _ = _run(monkeypatch, capsys, root, "place", fake=client(pages))
    assert code == 0, out
    return out


def test_target_series_cap_and_event_uniqueness_hold_across_sweeps(tmp_path, monkeypatch, capsys, register):
    register(target_per_arm=4, max_events_per_series_per_arm=2)
    root = tmp_path / "data"
    first = [fade("A1", "SA"), fade("A2", "SA"), fade("A3", "SA"), back("B1", "SB")]
    out = _place(monkeypatch, capsys, root, [first])
    assert (out["admitted"], out["skipped"]) == ({"no": 2, "yes": 1}, {"series_cap": 1})

    second = first + [back("B2", "SB"), back("B3", "SB"), fade("C1", "SC"), fade("C2", "SC"),
                      fade("D1", "SD"),
                      # The no arm is full, so the back sibling takes the event.
                      ev("SD", mkt("D2-A", "EV-D2", .08, .12), mkt("D2-B", "EV-D2", .88, .92))]
    out = _place(monkeypatch, capsys, root, [second[:5], second[5:]])
    assert out["admitted"] == {"no": 2, "yes": 2}
    assert out["skipped"] == {"event_used": 3, "series_cap": 2, "arm_full": 2}
    assert out["cohort_after"] == {"no": 4, "yes": 3}

    out = _place(monkeypatch, capsys, root, [second])
    assert (out["journalled"], out["cohort_after"]) == (0, {"no": 4, "yes": 3})

    rows = _journal(root)
    assert [r["ticker"] for r in rows] == ["A1", "A2", "B1", "B2", "C1", "C2", "D2-B"]
    assert len({r["event_ticker"] for r in rows}) == len(rows)
    a1 = rows[0]
    assert (a1["side"], a1["implied_prob"], a1["effective_entry_price"]) == pytest.approx(("no", .1, .92))
    assert a1["strategy_yes_probability"] == pytest.approx(.07)
    assert a1["protocol_hash"] == v2.PROTOCOL_HASH and a1["rule_name"] == "FLB-cohort-v2"

    code, card, _ = _run(monkeypatch, capsys, root, "scorecard")
    assert code == 0 and card["registered"]
    assert (card["counts"]["placed"], card["counts"]["distinct_series"]) == (7, 4)
    assert card["arms"]["no"]["max_series_share"] == {"series": "SA", "share": .5}
    assert card["arms"]["yes"]["max_series_share"] == pytest.approx({"series": "SB", "share": 2 / 3})


def test_v0_events_are_excluded(tmp_path, monkeypatch, capsys, register):
    register()
    v0_event = next(iter(v2.ForwardV2(tmp_path).excluded))
    out = _place(monkeypatch, capsys, tmp_path, [[fade("V0", "S", event=v0_event), fade("NEW", "S")]])
    assert (out["admitted"]["no"], out["skipped"]) == (1, {"event_used": 1})


@pytest.mark.parametrize("fail, stopped", [({0: 429}, "rate_limited"), ({0: 503}, "unreachable"),
                                           ({0: 403}, "all_failed"), ({1: 403}, "incomplete"),
                                           ({1: 429}, "rate_limited")])
def test_a_failed_sweep_exits_1_and_admits_nothing(tmp_path, monkeypatch, capsys, register, fail, stopped):
    register()
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "place",
                        fake=client([[fade("A", "S")], [fade("B", "S")]], fail=fail))
    assert (code, out["stopped"], out["journalled"]) == (1, stopped, 0)
    assert _journal(tmp_path) == []


def test_reconcile_settles_with_v1_accounting_and_is_idempotent(tmp_path, monkeypatch, capsys, register):
    register()
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1"), fade("B", "S2"), back("C", "S3"), back("D", "S4")]])
    markets = {"A": {"status": "settled", "result": "no", "settlement_value_dollars": "0.0000"},
               "B": {"status": "finalized", "result": "yes", "settlement_value_dollars": "1.0000"},
               "C": {"status": "active", "result": ""}}                     # D: 404
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(markets=markets))
    assert code == 0
    assert (out["settled_no"], out["settled_yes"], out["still_open"], out["errors"]) == (1, 1, 1, 1)
    rows = {(r["kind"], r["ticker"]): r for r in _journal(tmp_path)}
    a, settle_a = rows[("entry", "A")], rows[("settle", "A")]
    assert settle_a["net_pnl"] == pytest.approx(10 * (1 - a["effective_entry_price"]) - a["fee_at_entry"])
    assert settle_a["net_pnl_2x"] == pytest.approx(10 * (1 - a["effective_entry_price"]) - a["doubled_fee_at_entry"])

    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(markets=markets))
    assert (code, out["already_settled"], out["settled_total"]) == (0, 2, 2)
    assert len(_journal(tmp_path)) == 6


@pytest.mark.parametrize("status, stopped", [(403, "all_failed"), (429, "rate_limited"), (503, "unreachable")])
def test_reconcile_failures_exit_1(tmp_path, monkeypatch, capsys, register, status, stopped):
    register()
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1"), back("B", "S2")]])
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(market_status=status))
    assert (code, out["stopped"]) == (1, stopped)


def test_nonbinary_settlement_needs_adjudication(tmp_path, monkeypatch, capsys, register):
    register()
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1")]])
    markets = {"A": {"status": "settled", "result": "no", "settlement_value_dollars": "0.5000"}}
    with pytest.raises(ValueError, match="nonbinary"):
        v2.ForwardV2(tmp_path, client(markets=markets)).reconcile()


def _card(root):
    return json.loads((root / "forward_v2" / "scorecard.json").read_text())


def test_complete_cohort_runs_the_series_level_test(tmp_path, monkeypatch, capsys, register):
    register(target_per_arm=1, max_events_per_series_per_arm=1)
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1"), back("B", "S2")]])
    markets = {t: {"status": "settled", "result": "no"} for t in ("A", "B")}
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(markets=markets))
    assert (code, out["status"]) == (0, "FAIL")
    card = _card(tmp_path)
    fade_test, back_test = card["series_level_test"]["no"], card["series_level_test"]["yes"]
    # Fade at midpoint .10 resolved NO: no adverse win, P(K <= 0) = .9.
    # Back at .90 resolved NO: one adverse win, P(K <= 1) = 1.
    assert (fade_test["wins"], fade_test["n_series"], fade_test["cap"], back_test["wins"]) == (0, 1, 1, 1)
    assert fade_test["p_value"] == pytest.approx(.9) and back_test["p_value"] == pytest.approx(1.)
    assert not card["success_check"]["series_level_test_passes"]
    assert not card["success_check"]["PHASE2_SUCCESS"]


def test_a_complete_cohort_without_adverse_wins_passes(tmp_path, monkeypatch, capsys, register):
    # 40 events per arm, one per series, each with adverse probability .10:
    # P(K <= 0) = .9 ** 40 = .0148 <= .025, and every edge, Brier improvement and P&L is positive.
    register(target_per_arm=40, max_events_per_series_per_arm=1)
    fades = [fade(f"F{i:02d}", f"SF{i:02d}") for i in range(40)]
    backs = [back(f"B{i:02d}", f"SB{i:02d}") for i in range(40)]
    _place(monkeypatch, capsys, tmp_path, [fades + backs])
    settled_fades = {f"F{i:02d}": {"status": "settled", "result": "no"} for i in range(40)}
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(markets=settled_fades))
    assert (code, out["status"]) == (0, "INCOMPLETE")
    assert _card(tmp_path)["series_level_test"] is None          # no early look

    markets = {**settled_fades, **{f"B{i:02d}": {"status": "settled", "result": "yes"} for i in range(40)}}
    code, out, _ = _run(monkeypatch, capsys, tmp_path, "reconcile", fake=client(markets=markets))
    assert (code, out["status"]) == (0, "PASS")
    card = _card(tmp_path)
    for side in v2.SIDES:
        assert card["series_level_test"][side]["p_value"] == pytest.approx(.9 ** 40)
        assert card["series_level_test"][side]["n_series"] == 40
    assert card["success_check"]["PHASE2_SUCCESS"]


def test_scorecard_rejects_an_invalid_cohort(tmp_path, monkeypatch, capsys, register):
    register(max_events_per_series_per_arm=2)
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1"), fade("B", "S1")]])
    trader = v2.ForwardV2(tmp_path)
    a, b = trader.journal.entries
    with pytest.raises(ValueError, match="multiple entries"):
        v2.scorecard([a, replace(b, event_ticker=a.event_ticker)], [], trader.params)
    with pytest.raises(ValueError, match="series over its cap"):
        v2.scorecard([a, b], [], replace(trader.params, max_events_per_series_per_arm=1))


def test_a_journal_with_entries_needs_an_intact_registration(tmp_path, monkeypatch, capsys, register):
    rule, _ = register()
    _place(monkeypatch, capsys, tmp_path, [[fade("A", "S1")]])
    rule.write_text(rule.read_text().replace('"target_per_arm": 869', '"target_per_arm": 870'))
    for command in ("reconcile", "scorecard"):
        code, out, err = _run(monkeypatch, capsys, tmp_path, command, fake=client())
        assert (code, out) == (2, None) and "rule.json does not match" in err
