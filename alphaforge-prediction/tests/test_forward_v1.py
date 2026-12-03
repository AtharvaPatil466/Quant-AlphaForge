from dataclasses import replace
from time import time_ns

import pytest

from research.audit_forward_v0 import audit
from research.forward_v1 import ForwardV1, fair_count_probability, scorecard
from signals.strategy import OpenMarket, fee_dollars


def market(ticker, event, bid, ask):
    return OpenMarket(ticker, event, "SERIES", "Economics", .55, bid, ask, 100,
                      time_ns() + 86400 * 10**9)


def test_forward_entry_and_replay(tmp_path, monkeypatch):
    trader = ForwardV1(tmp_path)
    markets = [
        market("B", "EV-L", .1, .14), market("A", "EV-L", .08, .12),
        market("C", "EV-F", .88, .92), market("D", "EV-zero", 0, .02),
        market("E", "EV-one", .95, 1), market("F", "EV-cross", .12, .10),
        market("G", "KXGREENLAND-29", .05, .07),
    ]
    monkeypatch.setattr(trader, "_open_markets_from_events", lambda: (markets, len(markets)))
    assert trader.place(dry_run=True)["selected"] == 2
    assert trader.journal.entries == []
    assert trader.place()["journalled"] == 2
    assert trader.place()["journalled"] == 0
    reopened = ForwardV1(tmp_path)
    a, c = reopened.journal.entries
    assert (a.ticker, c.ticker) == ("A", "C")
    assert (a.side, c.side) == ("no", "yes")
    assert (a.effective_entry_price, c.effective_entry_price) == pytest.approx((.92, .92))
    assert (a.implied_prob, c.implied_prob) == pytest.approx((.1, .9))
    assert (a.strategy_yes_probability, c.strategy_yes_probability) == pytest.approx((.07, .93))
    assert a.fee_at_entry == fee_dollars(.92, 10)
    monkeypatch.setattr(reopened, "_fetch_market", lambda t: {"status": "settled", "result": "no"})
    result = reopened.reconcile()
    assert result["newly_settled"] == 2
    assert not result["phase2_success"]
    card = reopened.write_scorecard()
    assert card["arms"]["no"]["brier_improvement"] > 0
    assert card["arms"]["yes"]["brier_improvement"] < 0
    assert "fair_lower_tail" not in card["arms"]["no"]
    assert reopened.journal.settlements[0].net_pnl == pytest.approx(.8 - a.fee_at_entry)
    assert not (tmp_path / "paper").exists()
    assert reopened.reconcile()["newly_settled"] == 0
    with pytest.raises(ValueError, match="multiple entries"):
        scorecard([a, replace(a, ticker="NEW")], [])
    with pytest.raises(ValueError, match="nonbinary"):
        reopened.settle(a, "no", .5)


def test_exact_null_matches_enumeration_and_power():
    assert fair_count_probability([.1, .2], 1) == pytest.approx((.26, .98))
    assert fair_count_probability([.15]*1500, 197)[1] == pytest.approx(.021944448225)
    assert fair_count_probability([.12]*1500, 197)[1] == pytest.approx(.91646147431)
    record = audit()
    assert (record["resolved"], record["resolved_events"], record["valid_quoted_sides"]) == (123, 32, 80)
    assert record["net_repriced_valid_quotes"] == 16.95


def test_v1_single_fixed_endpoint(tmp_path, monkeypatch):
    import research.forward_v1 as v1

    monkeypatch.setattr(v1, "TARGET_PER_ARM", 2)
    trader = ForwardV1(tmp_path)
    markets = [market(f"T{i}", f"E{i}", .09, .11) for i in range(4)]
    markets += [market(f"F{i}", f"Fav{i}", .89, .91) for i in range(2)]
    monkeypatch.setattr(trader, "_open_markets_from_events", lambda: (markets, len(markets)))
    assert trader.place()["journalled"] == 4
    assert trader.place()["journalled"] == 0
    assert trader.write_scorecard()["status"] == "INCOMPLETE"
    monkeypatch.setattr(trader, "_fetch_market", lambda t: {"status": "settled", "result": "yes"})
    trader.reconcile()
    card = trader.write_scorecard()
    assert card["status"] == "FAIL"
    assert "fair_lower_tail" in card["arms"]["no"]
    assert card["arms"]["no"]["brier_improvement"] < 0
    assert not card["success_check"]["PHASE2_SUCCESS"]
