"""v0 settlements-only appendix: fake Kalshi session, no network."""
import json
from dataclasses import asdict

import pytest

import research.v0_appendix as appendix
from ingest.kalshi_client import KalshiClient, KalshiClientConfig
from research.audit_forward_v0 import DIRECTORY as FROZEN_DIR
from research.audit_forward_v0 import read_frozen_journal
from research.paper_trader import settle_entry
from tests.conftest import FakeResponse, FakeSession

OPEN = appendix.open_v0_entries()
YES, NO, ACTIVE = sorted(OPEN)[:3]
FROZEN_SETTLED = next(r["ticker"] for r in read_frozen_journal() if r["kind"] == "settle")


def _client(markets, status=404, max_attempts=3):
    """KalshiClient over a scripted session: ticker -> market dict, else ``status``."""
    def router(url, params):
        ticker = url.rsplit("/", 1)[-1]
        if ticker in markets:
            return FakeResponse(200, _json={"market": {"ticker": ticker, **markets[ticker]}})
        return FakeResponse(status, _json={"error": {"message": "not found"}})
    cfg = KalshiClientConfig(rate_limit_seconds=0.0, max_attempts=max_attempts)
    return KalshiClient(cfg, session=FakeSession(router=router))


MARKETS = {
    YES: {"status": "settled", "result": "yes", "settlement_value_dollars": "1.0000"},
    NO: {"status": "finalized", "result": "no", "settlement_value_dollars": "0.0000"},
    ACTIVE: {"status": "active", "result": ""},
    FROZEN_SETTLED: {"status": "settled", "result": "yes"},
}


def _frozen_bytes():
    return {p.name: p.read_bytes() for p in FROZEN_DIR.iterdir()}


def _lines(root):
    path = root / appendix.APPENDIX_DIR / appendix.APPENDIX_FILE
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_reconcile_settles_only_open_v0_tickers_once(tmp_path):
    frozen = _frozen_bytes()
    client = _client(MARKETS)
    out = appendix.reconcile(tmp_path, client)
    assert (out["open_v0"], out["settled_yes"], out["settled_no"], out["still_open"]) == (571, 1, 1, 1)
    assert (out["errors"], out["unchecked"], out["stopped"]) == (568, 0, None)
    requested = {url.rsplit("/", 1)[-1] for url, _ in client.session.calls}
    assert requested == set(OPEN)                      # the frozen-settled ticker is never fetched
    rows = _lines(tmp_path)
    assert [(r["kind"], r["ticker"]) for r in rows] == [("settle", YES), ("settle", NO)]
    expected = asdict(settle_entry(OPEN[YES], "yes", 1.0))
    assert {**rows[0], "settled_ts": ""} == {**expected, "settled_ts": ""}
    assert sorted(p.name for p in tmp_path.rglob("*")) == [".lock", "settlements.jsonl", "v0_appendix"]

    again = appendix.reconcile(tmp_path, _client(MARKETS))
    assert (again["already_settled"], again["settled_yes"], again["settled_no"]) == (2, 0, 0)
    assert len(_lines(tmp_path)) == 2
    assert _frozen_bytes() == frozen


def test_dry_run_writes_nothing(tmp_path):
    out = appendix.reconcile(tmp_path, _client(MARKETS), dry_run=True)
    assert (out["settled_yes"], out["settled_no"], out["still_open"], out["errors"]) == (1, 1, 1, 568)
    assert list(tmp_path.iterdir()) == []


def test_cli_dry_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(appendix, "KalshiClient", lambda: _client(MARKETS))
    assert appendix.main(["reconcile", "--dry-run", "--output-root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["settled_yes"] == 1
    assert list(tmp_path.iterdir()) == []


def test_nonbinary_settlement_raises(tmp_path):
    markets = {YES: {"status": "settled", "result": "yes", "settlement_value_dollars": "0.5000"}}
    with pytest.raises(ValueError, match="nonbinary"):
        appendix.reconcile(tmp_path, _client(markets))
    assert not (tmp_path / appendix.APPENDIX_DIR / appendix.APPENDIX_FILE).exists()


def test_unknown_ticker_and_entries_rejected(tmp_path):
    path = tmp_path / appendix.APPENDIX_DIR / appendix.APPENDIX_FILE
    journal = appendix.AppendixJournal(path, OPEN)
    record = settle_entry(OPEN[YES], "yes", 1.0)
    for ticker in ("NOT-A-V0-TICKER", FROZEN_SETTLED):
        with pytest.raises(ValueError, match="not an open v0 entry"):
            journal.add_settlement(type(record)(**{**asdict(record), "ticker": ticker}))
    with pytest.raises(ValueError, match="settlements only"):
        journal.add_entry(OPEN[YES])
    journal.add_settlement(record)
    with pytest.raises(ValueError, match="already settled"):
        journal.add_settlement(record)

    path.write_text(json.dumps({**asdict(record), "ticker": "NOT-A-V0-TICKER"}) + "\n")
    with pytest.raises(ValueError, match="not an open v0 entry"):
        appendix.reconcile(tmp_path, _client(MARKETS))


@pytest.mark.parametrize("status, stopped", [(429, "rate_limited"), (503, "unreachable")])
def test_exhausted_retries_stop_the_pass(tmp_path, monkeypatch, status, stopped):
    monkeypatch.setattr(appendix, "KalshiClient", lambda: _client({}, status=status, max_attempts=1))
    assert appendix.main(["reconcile", "--output-root", str(tmp_path)]) == 1
    out = appendix.reconcile(tmp_path, _client({}, status=status, max_attempts=1))
    assert (out["stopped"], out["unchecked"], out["errors"]) == (stopped, 571, 0)
    assert not (tmp_path / appendix.APPENDIX_DIR / appendix.APPENDIX_FILE).exists()


def test_every_ticker_failing_is_a_failed_pass(tmp_path, monkeypatch):
    # A blanket 403 (e.g. geo-block) must exit 1 so the dead-man does not see a healthy run.
    monkeypatch.setattr(appendix, "KalshiClient", lambda: _client({}, status=403))
    assert appendix.main(["reconcile", "--output-root", str(tmp_path)]) == 1
    out = appendix.reconcile(tmp_path, _client({}, status=403))
    assert (out["stopped"], out["errors"], out["unchecked"]) == ("all_failed", 571, 0)


def test_refuses_to_write_under_frozen_v0():
    with pytest.raises(ValueError, match="frozen_v0"):
        appendix.reconcile(FROZEN_DIR, _client(MARKETS), dry_run=True)
