"""Crash-safe hourly parquet store for book snapshots and trade events.

Layout under the root data directory:

    data/
      book_snapshots/
        2026-05-17/
          14/
            part-1779026400123456000.parquet   # one immutable file per flush
            part-1779026430123456000.parquet
          15/ ...
          13.parquet                           # LEGACY: one file per hour
      trades/
        2026-05-17/
          14/part-<time_ns>.parquet ...
      _gaps.jsonl                # one line per resync / gap event, append-only
      _trades_checkpoint.json    # trade-poller resume cursor (see below)

Path pattern: ``<root>/<table>/<YYYY-MM-DD>/<HH>/part-<19-digit time_ns>.parquet``
where the hour bucket is the row's ``local_ts_ns`` hour (UTC). Part names sort
in write order. Rows are batched in memory and flushed every
FLUSH_INTERVAL_SECONDS, on hour roll, and on close; a hard kill loses at most
the unflushed buffer (the trade poller re-fetches it from the checkpoint).

Each flush writes ``<HH>/.part-<time_ns>.parquet.tmp`` (fsync'd), then
``os.replace``s it to the final name and fsyncs the directory, so a finished
part is complete or absent -- never truncated -- and a restart in the same hour
adds parts instead of overwriting. Temp files never match ``*.parquet``.

Data written before 2026-12 uses the legacy ``<day>/<HH>.parquet`` layout (one
long-lived ParquetWriter per hour). Readers MUST go through
``day_parquet_files`` / ``hour_parquet_files``, which return both layouts.

All timestamps are nanosecond ints. The book snapshot row layout is
flat — bid_px_1..N, bid_sz_1..N, ask_px_1..N, ask_sz_1..N — for fast
columnar reads downstream.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import pyarrow as pa
import pyarrow.parquet as pq

from .book import BookSnapshot

if TYPE_CHECKING:
    from .binance_ws import TradeEvent


log = logging.getLogger(__name__)


FLUSH_INTERVAL_SECONDS = 30
BOOK_LEVELS = 20


# --- schemas ----------------------------------------------------------------


def _book_schema(levels: int = BOOK_LEVELS) -> pa.Schema:
    fields = [
        pa.field("exchange_ts_ns", pa.int64()),
        pa.field("local_ts_ns", pa.int64()),
        pa.field("last_update_id", pa.int64()),
        pa.field("mid", pa.float64()),
        pa.field("spread", pa.float64()),
    ]
    for i in range(1, levels + 1):
        fields.append(pa.field(f"bid_px_{i}", pa.float64()))
        fields.append(pa.field(f"bid_sz_{i}", pa.float64()))
    for i in range(1, levels + 1):
        fields.append(pa.field(f"ask_px_{i}", pa.float64()))
        fields.append(pa.field(f"ask_sz_{i}", pa.float64()))
    return pa.schema(fields)


def _trade_schema() -> pa.Schema:
    return pa.schema([
        pa.field("exchange_ts_ns", pa.int64()),
        pa.field("local_ts_ns", pa.int64()),
        pa.field("agg_trade_id", pa.int64()),
        pa.field("price", pa.float64()),
        pa.field("size", pa.float64()),
        pa.field("is_buyer_maker", pa.bool_()),
    ])


# --- on-disk layout ----------------------------------------------------------


PART_PREFIX = "part-"
TMP_SUFFIX = ".tmp"


def hour_parquet_files(day_dir: Path, hour: str) -> list[Path]:
    """Committed parquet files for one ``HH`` bucket of ``day_dir``: the legacy
    ``<HH>.parquet`` (if any) first, then ``<HH>/part-*.parquet`` in write order."""
    legacy = day_dir / f"{hour}.parquet"
    head = [legacy] if legacy.is_file() else []
    return head + sorted((day_dir / hour).glob("*.parquet"))


def day_parquet_files(day_dir: Path) -> list[Path]:
    """Committed parquet files for one ``YYYY-MM-DD`` directory, in hour order,
    across both the legacy and the part-per-flush layout. Temp files excluded."""
    if not day_dir.is_dir():
        return []
    hours = {p.stem for p in day_dir.glob("*.parquet")}
    hours |= {p.name for p in day_dir.iterdir() if p.is_dir()}
    return [f for h in sorted(hours) for f in hour_parquet_files(day_dir, h)]


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _new_part_path(hour_dir: Path) -> Path:
    """A part name not yet on disk. Bumping past an existing name (clock step
    backwards across a restart) keeps os.replace from ever clobbering data."""
    ns = time.time_ns()
    while (hour_dir / f"{PART_PREFIX}{ns:019d}.parquet").exists():
        ns += 1
    return hour_dir / f"{PART_PREFIX}{ns:019d}.parquet"


def _tmp_path(final: Path) -> Path:
    return final.with_name(f".{final.name}{TMP_SUFFIX}")


def _write_durable_tmp(table: pa.Table, tmp: Path) -> None:
    with tmp.open("wb") as f:
        pq.write_table(table, f, compression="zstd")
        f.flush()
        os.fsync(f.fileno())


def _commit(tmp: Path, final: Path) -> None:
    """Atomically publish ``tmp`` as ``final`` and make the rename durable
    (including the hour/day directory entries, which may be new)."""
    os.replace(tmp, final)
    for d in (final.parent, final.parent.parent, final.parent.parent.parent):
        _fsync_dir(d)


# --- writer -----------------------------------------------------------------


@dataclass
class _BucketWriter:
    hour_dir: Path
    schema: pa.Schema
    rows: list[dict] = None
    last_flush_ns: int = 0

    def __post_init__(self) -> None:
        if self.rows is None:
            self.rows = []
        self.last_flush_ns = time.time_ns()

    def append(self, row: dict) -> None:
        self.rows.append(row)

    def flush(self) -> Optional[Path]:
        """Write buffered rows as one new immutable part; return its path."""
        if not self.rows:
            return None
        self.hour_dir.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pylist(self.rows, schema=self.schema)
        final = _new_part_path(self.hour_dir)
        tmp = _tmp_path(final)
        _write_durable_tmp(table, tmp)
        _commit(tmp, final)
        self.rows = []
        self.last_flush_ns = time.time_ns()
        return final

    def close(self) -> None:
        self.flush()


class ParquetStore:
    """Append-only, crash-safe hourly parquet store for book + trades + gaps."""

    def __init__(self, root: Path, levels: int = BOOK_LEVELS) -> None:
        self.root = Path(root)
        self.levels = levels
        self._book_schema = _book_schema(levels)
        self._trade_schema = _trade_schema()
        self._book_writer: Optional[_BucketWriter] = None
        self._trade_writer: Optional[_BucketWriter] = None
        self._current_book_hour: Optional[str] = None
        self._current_trade_hour: Optional[str] = None
        self._gaps_path = self.root / "_gaps.jsonl"

    # -- public --------------------------------------------------------------

    def write_book_snapshot(self, snap: BookSnapshot) -> None:
        bucket = self._hour_bucket(snap.local_ts_ns)
        if bucket != self._current_book_hour:
            if self._book_writer is not None:
                self._book_writer.close()
            hour_dir = self.root / "book_snapshots" / bucket[:10] / bucket[11:13]
            self._book_writer = _BucketWriter(hour_dir=hour_dir, schema=self._book_schema)
            self._current_book_hour = bucket

        row = {
            "exchange_ts_ns": int(snap.exchange_ts_ns),
            "local_ts_ns": int(snap.local_ts_ns),
            "last_update_id": int(snap.last_update_id),
            "mid": snap.mid if snap.mid is not None else float("nan"),
            "spread": snap.spread if snap.spread is not None else float("nan"),
        }
        for i in range(self.levels):
            if i < len(snap.bids):
                row[f"bid_px_{i+1}"] = float(snap.bids[i][0])
                row[f"bid_sz_{i+1}"] = float(snap.bids[i][1])
            else:
                row[f"bid_px_{i+1}"] = float("nan")
                row[f"bid_sz_{i+1}"] = float("nan")
            if i < len(snap.asks):
                row[f"ask_px_{i+1}"] = float(snap.asks[i][0])
                row[f"ask_sz_{i+1}"] = float(snap.asks[i][1])
            else:
                row[f"ask_px_{i+1}"] = float("nan")
                row[f"ask_sz_{i+1}"] = float("nan")
        self._book_writer.append(row)
        self._maybe_flush(self._book_writer)

    def write_trade(self, t: TradeEvent) -> None:
        bucket = self._hour_bucket(t.local_ts_ns)
        if bucket != self._current_trade_hour:
            if self._trade_writer is not None:
                self._trade_writer.close()
            hour_dir = self.root / "trades" / bucket[:10] / bucket[11:13]
            self._trade_writer = _BucketWriter(hour_dir=hour_dir, schema=self._trade_schema)
            self._current_trade_hour = bucket

        self._trade_writer.append({
            "exchange_ts_ns": int(t.exchange_ts_ns),
            "local_ts_ns": int(t.local_ts_ns),
            "agg_trade_id": int(t.agg_trade_id),
            "price": float(t.price),
            "size": float(t.size),
            "is_buyer_maker": bool(t.is_buyer_maker),
        })
        self._maybe_flush(self._trade_writer)

    def write_gap(self, gap: dict) -> None:
        self._gaps_path.parent.mkdir(parents=True, exist_ok=True)
        with self._gaps_path.open("a") as f:
            f.write(json.dumps(gap) + "\n")

    def close(self) -> None:
        if self._book_writer is not None:
            self._book_writer.close()
        if self._trade_writer is not None:
            self._trade_writer.close()

    # -- internals -----------------------------------------------------------

    @staticmethod
    def _hour_bucket(ts_ns: int) -> str:
        dt = datetime.fromtimestamp(ts_ns / 1e9, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H")

    @staticmethod
    def _maybe_flush(writer: _BucketWriter) -> None:
        if time.time_ns() - writer.last_flush_ns >= FLUSH_INTERVAL_SECONDS * 1_000_000_000:
            writer.flush()
