"""Kill the real collector process mid-hour, restart it, and prove nothing is lost.

The crash semantics are real, not mocked: the collector runs as a separate
Python process (`collector.run_collector._run`, the production wiring of store,
checkpoint and REST poller) and is SIGKILLed — no `close()`, no flush, no signal
handler. Only the sources are stubbed: the trade poller talks real HTTP to a
local aggTrades stub that pages by `fromId` like Binance, and the WebSocket
book source idles so the test needs no network.

After several kills at arbitrary points and a final graceful stop, every trade
id the stub ever served must be on disk exactly once, every parquet file must be
readable, and no trade-id gap may have been recorded.
"""

from __future__ import annotations

import json
import os
import random
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq

from collector.storage import load_trade_checkpoint

SUBPROJECT = Path(__file__).resolve().parents[1]
TOTAL_TRADES = 6000      # ids 1..TOTAL_TRADES, then the stub goes quiet
TRADES_PER_REQUEST = 23  # stub "produces" this many new trades per request
KILLS = 3
WAIT_TIMEOUT_S = 30.0

# Child process: production `_run`, stub sources, fast flushes.
CHILD = r"""
import asyncio, functools, sys
from pathlib import Path
import collector.run_collector as rc
import collector.storage as storage
from collector.rest_trade_poller import RestTradePoller

storage.FLUSH_INTERVAL_SECONDS = 0.05

class _IdleBook:
    def __init__(self, symbol):
        pass
    async def run(self):
        await asyncio.Event().wait()
        yield

rc.BinanceFuturesCollector = _IdleBook
rc.RestTradePoller = functools.partial(
    RestTradePoller, base_url=sys.argv[1], poll_interval_s=0.01)
out = Path(sys.argv[2])
asyncio.run(rc._run("BTCUSDT", out, out / "logs"))
"""


class _AggTradesStub:
    """Minimal fapi/v1/aggTrades: contiguous ids, fromId paging, cold-start tail."""

    def __init__(self) -> None:
        self.available = 0
        self.max_from_id = 0
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                q = parse_qs(urlparse(self.path).query)
                limit = int(q["limit"][0])
                with stub.lock:
                    stub.available = min(TOTAL_TRADES, stub.available + TRADES_PER_REQUEST)
                    if "fromId" in q:
                        start = int(q["fromId"][0])
                        stub.max_from_id = max(stub.max_from_id, start)
                    else:
                        start = max(1, stub.available - limit + 1)
                    ids = range(start, min(stub.available, start + limit - 1) + 1)
                body = json.dumps([
                    {"a": i, "p": "50000.0", "q": "0.001", "f": i, "l": i,
                     "T": 1_780_000_000_000 + i, "m": i % 2 == 0}
                    for i in ids
                ]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-MBX-USED-WEIGHT-1M", "0")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/fapi/v1/aggTrades"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def _start(stub: _AggTradesStub, out: Path, log: Path) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": str(SUBPROJECT)}
    with log.open("ab") as fh:
        return subprocess.Popen([sys.executable, "-c", CHILD, stub.url, str(out)],
                                cwd=SUBPROJECT, env=env, stdout=fh, stderr=fh)


def _wait_for(pred, proc: subprocess.Popen, log: Path, what: str) -> None:
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while not pred():
        if proc.poll() is not None:
            raise AssertionError(f"collector exited ({proc.returncode}) waiting for "
                                 f"{what}:\n{log.read_text()[-3000:]}")
        if time.monotonic() > deadline:
            proc.kill()
            raise AssertionError(f"timed out waiting for {what}:\n{log.read_text()[-3000:]}")
        time.sleep(0.02)


def test_sigkill_mid_hour_then_restart_loses_and_duplicates_nothing(tmp_path: Path):
    stub = _AggTradesStub()
    out = tmp_path / "data"
    log = tmp_path / "collector.log"
    rng = random.Random(20261203)

    try:
        for _ in range(KILLS):
            before = load_trade_checkpoint(out) or 0
            proc = _start(stub, out, log)
            # Let this run make durable progress, then kill it at an arbitrary point.
            _wait_for(lambda: (load_trade_checkpoint(out) or 0) >= before + 300,
                      proc, log, "durable progress")
            time.sleep(rng.uniform(0.0, 0.1))
            proc.send_signal(signal.SIGKILL)
            proc.wait()
        assert (load_trade_checkpoint(out) or 0) < TOTAL_TRADES, "kills must land mid-stream"

        # Final run drains the source, then stops gracefully (flushes its buffer).
        proc = _start(stub, out, log)
        _wait_for(lambda: stub.max_from_id > TOTAL_TRADES, proc, log, "source drained")
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=WAIT_TIMEOUT_S) == 0, log.read_text()[-3000:]
    finally:
        stub.server.shutdown()

    files = sorted((out / "trades").rglob("*.parquet"))
    assert files, "no trade parts written"
    ids: list[int] = []
    for f in files:
        ids += pq.read_table(f).column("agg_trade_id").to_pylist()  # every file readable
    assert sorted(ids) == list(range(1, TOTAL_TRADES + 1))  # all present, exactly once
    assert load_trade_checkpoint(out) == TOTAL_TRADES

    gaps_path = out / "_gaps.jsonl"
    gaps = gaps_path.read_text().splitlines() if gaps_path.exists() else []
    assert not [g for g in gaps if "trade_id_gap" in g], gaps
