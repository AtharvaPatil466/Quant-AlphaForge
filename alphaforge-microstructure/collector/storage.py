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
      _trades_checkpoint.json    # trade-poller resume cursor (see TRADE CHECKPOINT)

Path pattern: ``<root>/<table>/<YYYY-MM-DD>/<HH>/part-<19-digit time_ns>.parquet``
where the hour bucket is the row's ``local_ts_ns`` hour (UTC). Part names sort
in write order. Rows are batched in memory and flushed every
FLUSH_INTERVAL_SECONDS, on hour roll, and on close; a hard kill loses at most
the unflushed buffer (the trade poller re-fetches it from the checkpoint).

Each flush writes ``<HH>/.part-<time_ns>.parquet.tmp`` (fsync'd), then
``os.replace``s it to the final name and fsyncs the directory, so a finished
part is complete or absent -- never truncated -- and a restart in the same hour
adds parts instead of overwriting. Temp files never match ``*.parquet``.

TRADE CHECKPOINT. ``_trades_checkpoint.json`` holds the last agg_trade_id that
is durably on disk, so a restarted poller resumes at ``fromId = id + 1`` with no
loss and no duplicate. It must never run ahead of the parquet data. Each trade
flush, after the part's temp file is fsync'd and BEFORE it is renamed, records
``{"committed_through": <previous id>, "pending_part": <part path relative to
root>, "pending_through": <max id in the part>}`` (temp + fsync + os.replace).
Recovery (``load_trade_checkpoint``) trusts ``pending_through`` only if the
pending part exists, else ``committed_through``. A kill at any instant
therefore resumes exactly after the last published part (exactly-once).

Data written before 2026-12 uses the legacy ``<day>/<HH>.parquet`` layout (one
long-lived ParquetWriter per hour). Readers MUST go through
``day_parquet_files`` / ``hour_parquet_files``, which return both layouts.

COMPACTION. ``python -m collector.compact`` (daily) folds each finished hour's
legacy file + parts into one ``<HH>/compact-<N>.parquet``, N = the newest part
ns it covers; readers skip everything it covers, so a crash mid-compaction
never shows a row twice. It also deletes stale ``.tmp`` files.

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
from typing import TYPE_CHECKING, BinaryIO, Callable, Iterable, Optional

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
COMPACT_PREFIX = "compact-"
TMP_SUFFIX = ".tmp"


def name_ns(path: Path) -> int:
    """The 19-digit time_ns in ``part-<ns>.parquet`` / ``compact-<ns>.parquet``."""
    return int(path.name.split("-", 1)[1][: -len(".parquet")])


def latest_compact(hour_dir: Path) -> Optional[Path]:
    """Newest ``compact-<ns>.parquet`` in ``hour_dir``; any older one is a
    crash leftover it supersedes (see collector.compact)."""
    compacts = sorted(hour_dir.glob(f"{COMPACT_PREFIX}*.parquet"))
    return compacts[-1] if compacts else None


def hour_parquet_files(day_dir: Path, hour: str) -> list[Path]:
    """Committed parquet files for one ``HH`` bucket of ``day_dir``, every row
    exactly once, in write order.

    Uncompacted: the legacy ``<HH>.parquet`` (if any), then ``<HH>/part-*``.
    Compacted: ``<HH>/compact-<N>.parquet`` holds every row of the legacy file
    and of all parts with ns <= N, so those are skipped even if a crash left
    them on disk; parts with ns > N (written after compaction) follow it."""
    hour_dir = day_dir / hour
    parts = sorted(hour_dir.glob(f"{PART_PREFIX}*.parquet"))
    compacted = latest_compact(hour_dir)
    if compacted is not None:
        covered = name_ns(compacted)
        return [compacted] + [p for p in parts if name_ns(p) > covered]
    legacy = day_dir / f"{hour}.parquet"
    return ([legacy] if legacy.is_file() else []) + parts


def is_published(part: Path) -> bool:
    """A part is durably on disk as itself or folded into a covering compact file."""
    if part.is_file():
        return True
    compacted = latest_compact(part.parent)
    return compacted is not None and name_ns(part) <= name_ns(compacted)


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


def _durable_write(tmp: Path, write: Callable[[BinaryIO], object]) -> None:
    with tmp.open("wb") as f:
        write(f)
        f.flush()
        os.fsync(f.fileno())


def _replace_durably(tmp: Path, final: Path, dirs: Iterable[Path]) -> None:
    """Atomically publish ``tmp`` as ``final``; fsync ``dirs`` so the rename
    (and any freshly created directory entries) survive power loss."""
    os.replace(tmp, final)
    for d in dirs:
        _fsync_dir(d)


# --- trade resume checkpoint -------------------------------------------------


CHECKPOINT_NAME = "_trades_checkpoint.json"


def load_trade_checkpoint(root: Path) -> Optional[int]:
    """Last agg_trade_id durably on disk under ``root``, or None (cold start).
    See TRADE CHECKPOINT in the module docstring for the protocol."""
    path = Path(root) / CHECKPOINT_NAME
    if not path.exists():
        return None
    try:
        state = json.loads(path.read_text())
    except ValueError as e:
        # Written atomically, so this is not a torn write. Refuse to guess: a
        # silent cold start would skip trades without recording a gap.
        raise RuntimeError(f"corrupt trade checkpoint {path}: {e}") from e
    pending = state.get("pending_part")
    # Compaction may have folded the pending part into compact-<N>.parquet;
    # its rows are still on disk, so resuming before them would duplicate.
    if pending and is_published(Path(root) / pending):
        return int(state["pending_through"])
    committed = state.get("committed_through")
    return None if committed is None else int(committed)


class _TradeCheckpoint:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / CHECKPOINT_NAME
        self.committed: Optional[int] = load_trade_checkpoint(root)
        self._staged: Optional[int] = None

    def stage(self, rows: list[dict], part: Path) -> None:
        """Record intent to publish ``part``; call after its temp file is durable."""
        self._staged = max(int(r["agg_trade_id"]) for r in rows)
        state = {
            "committed_through": self.committed,
            "pending_part": part.relative_to(self.root).as_posix(),
            "pending_through": self._staged,
        }
        tmp = self.path.with_name(f".{self.path.name}{TMP_SUFFIX}")
        _durable_write(tmp, lambda f: f.write(json.dumps(state).encode()))
        _replace_durably(tmp, self.path, [self.root])

    def commit(self) -> None:
        """The staged part is published; advance the in-memory cursor."""
        self.committed = self._staged


# --- writer -----------------------------------------------------------------


@dataclass
class _BucketWriter:
    hour_dir: Path
    schema: pa.Schema
    checkpoint: Optional[_TradeCheckpoint] = None  # trades only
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
        _durable_write(tmp, lambda f: pq.write_table(table, f, compression="zstd"))
        if self.checkpoint is not None:
            self.checkpoint.stage(self.rows, final)
        _replace_durably(tmp, final, [self.hour_dir, self.hour_dir.parent,
                                      self.hour_dir.parent.parent])
        if self.checkpoint is not None:
            self.checkpoint.commit()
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
        self._trade_checkpoint = _TradeCheckpoint(self.root)

    # -- public --------------------------------------------------------------

    @property
    def trade_checkpoint(self) -> Optional[int]:
        """Last agg_trade_id durably on disk (resume the poller after it)."""
        return self._trade_checkpoint.committed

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
            self._trade_writer = _BucketWriter(hour_dir=hour_dir, schema=self._trade_schema,
                                               checkpoint=self._trade_checkpoint)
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
