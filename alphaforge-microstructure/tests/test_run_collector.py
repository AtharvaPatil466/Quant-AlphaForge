"""Smoke tests for the collector entrypoint wiring (collector/run_collector.py).

These guard the `main()` startup path — the part NOT exercised by driving `_run`
directly. A 2026-06-24 regression shipped a `NameError: name 'time' is not
defined` in `_configure_logging` (the `import time` was dropped during a refactor)
that every unit test missed because they configured logging themselves; only the
real launchd path called `_configure_logging`, so it crash-looped under the
supervisor. This module exercises that path so the class of bug fails in CI.
"""

from __future__ import annotations

from pathlib import Path

import collector.run_collector as rc


def test_module_imports_with_all_referenced_names():
    """Importing the module and touching its public entry must not NameError."""
    assert callable(rc.main)
    assert callable(rc._configure_logging)


def test_configure_logging_creates_a_logfile(tmp_path: Path):
    """The exact path that crash-looped under launchd: build the timestamped log
    filename and open the handlers. Must run clean and produce a log file."""
    log_dir = tmp_path / "logs"
    rc._configure_logging(log_dir)
    written = list(log_dir.glob("collector_*.log"))
    assert len(written) == 1, f"expected one collector log, found {written}"


def test_constructs_both_data_sources():
    """The two sources wired into _run must both construct without error."""
    from collector.binance_ws import BinanceFuturesCollector
    from collector.rest_trade_poller import RestTradePoller

    assert BinanceFuturesCollector(symbol="BTCUSDT").symbol == "BTCUSDT"
    assert RestTradePoller(symbol="BTCUSDT").symbol == "BTCUSDT"


def test_run_resumes_poller_from_checkpoint_and_records_trade_gaps(tmp_path: Path):
    """_run must seed the poller from the store's durable checkpoint and route
    poller gap events into _gaps.jsonl (what health_check alarms on)."""
    import asyncio
    import json

    from collector.binance_ws import TradeEvent
    from collector.storage import ParquetStore

    seed = ParquetStore(tmp_path)
    seed.write_trade(TradeEvent(exchange_ts_ns=1, local_ts_ns=1, agg_trade_id=99,
                                price=1.0, size=1.0, is_buyer_maker=False))
    seed.close()

    seen: dict = {}

    class _IdleBook:
        def __init__(self, symbol):
            pass

        async def run(self):
            await asyncio.Event().wait()
            yield  # pragma: no cover — never reached

    class _FakePoller:
        def __init__(self, symbol, start_after_id=None, on_gap=None):
            seen["start_after_id"] = start_after_id
            self.on_gap = on_gap

        async def run(self):
            self.on_gap({"reason": "trade_id_gap:100..101", "ts_ns": 5})
            raise RuntimeError("stop")
            yield  # pragma: no cover

    orig = (rc.BinanceFuturesCollector, rc.RestTradePoller)
    rc.BinanceFuturesCollector, rc.RestTradePoller = _IdleBook, _FakePoller
    try:
        try:
            asyncio.run(rc._run("BTCUSDT", tmp_path, tmp_path / "logs"))
        except RuntimeError as e:
            assert str(e) == "stop"
    finally:
        rc.BinanceFuturesCollector, rc.RestTradePoller = orig

    assert seen["start_after_id"] == 99
    gaps = [json.loads(line) for line in (tmp_path / "_gaps.jsonl").read_text().splitlines()]
    assert gaps == [{"reason": "trade_id_gap:100..101", "ts_ns": 5}]
