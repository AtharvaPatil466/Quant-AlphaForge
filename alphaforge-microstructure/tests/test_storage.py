"""Round-trip tests for ParquetStore.

The parquet store is the immutable Phase 0 artifact. If a value written
by the live collector cannot be read back identically, every downstream
signal computation is silently wrong. These tests assert the round-trip
identity at the type level and the value level for both tables.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from collector.book import BookSnapshot
from collector.binance_ws import TradeEvent
from collector.storage import (
    ParquetStore,
    _book_schema,
    _trade_schema,
    day_parquet_files,
    hour_parquet_files,
    load_trade_checkpoint,
)


# --- schema-level invariants ----------------------------------------------


def test_book_schema_field_count():
    """20 levels × 2 sides × 2 (px+sz) + 5 header fields = 85 columns."""
    s = _book_schema(levels=20)
    assert len(s) == 85


def test_book_schema_levels_parameter():
    s5 = _book_schema(levels=5)
    s20 = _book_schema(levels=20)
    assert len(s20) - len(s5) == (20 - 5) * 4


def test_trade_schema_columns():
    s = _trade_schema()
    assert s.names == [
        "exchange_ts_ns",
        "local_ts_ns",
        "agg_trade_id",
        "price",
        "size",
        "is_buyer_maker",
    ]


# --- value-level round-trip -----------------------------------------------


def _make_snapshot(ts_ns: int, last_update_id: int = 42) -> BookSnapshot:
    bids = [(99.0 - i * 0.1, 1.0 + i) for i in range(5)]
    asks = [(101.0 + i * 0.1, 1.0 + i) for i in range(5)]
    return BookSnapshot(
        exchange_ts_ns=ts_ns,
        local_ts_ns=ts_ns + 1_000,
        last_update_id=last_update_id,
        bids=bids,
        asks=asks,
    )


def _make_trade(ts_ns: int, agg_id: int = 1) -> TradeEvent:
    return TradeEvent(
        exchange_ts_ns=ts_ns,
        local_ts_ns=ts_ns + 500,
        agg_trade_id=agg_id,
        price=50_000.5,
        size=0.123,
        is_buyer_maker=False,
    )


def test_book_round_trip_preserves_top_levels(tmp_path: Path):
    store = ParquetStore(tmp_path, levels=20)
    ts = int(datetime(2026, 5, 18, 14, 30, tzinfo=timezone.utc).timestamp() * 1e9)
    snap = _make_snapshot(ts)
    store.write_book_snapshot(snap)
    store.close()

    files = day_parquet_files(tmp_path / "book_snapshots" / "2026-05-18")
    assert len(files) == 1
    assert files[0].parent.name == "14"
    assert files[0].name.startswith("part-")

    table = pq.read_table(files[0])
    df = table.to_pandas()
    assert len(df) == 1
    row = df.iloc[0]
    assert int(row["exchange_ts_ns"]) == ts
    assert int(row["last_update_id"]) == 42
    assert row["mid"] == 100.0
    assert row["spread"] == 2.0
    # Top bid level survives intact
    assert row["bid_px_1"] == 99.0
    assert row["bid_sz_1"] == 1.0
    assert row["ask_px_1"] == 101.0
    # Levels past what we wrote are NaN (we wrote 5, schema holds 20)
    import math
    assert math.isnan(row["bid_px_6"])
    assert math.isnan(row["ask_sz_20"])


def test_trade_round_trip(tmp_path: Path):
    store = ParquetStore(tmp_path)
    ts = int(datetime(2026, 5, 18, 9, 15, tzinfo=timezone.utc).timestamp() * 1e9)
    t = _make_trade(ts, agg_id=999)
    store.write_trade(t)
    store.close()

    files = hour_parquet_files(tmp_path / "trades" / "2026-05-18", "09")
    assert len(files) == 1
    table = pq.read_table(files[0])
    df = table.to_pandas()
    assert len(df) == 1
    row = df.iloc[0]
    assert int(row["agg_trade_id"]) == 999
    assert row["price"] == 50_000.5
    assert row["size"] == 0.123
    assert row["is_buyer_maker"] is False or row["is_buyer_maker"] == 0


# --- hourly bucketing -----------------------------------------------------


def test_hourly_roll_creates_separate_files(tmp_path: Path):
    store = ParquetStore(tmp_path)
    base = datetime(2026, 5, 18, 14, 59, 0, tzinfo=timezone.utc)
    ts_before = int(base.timestamp() * 1e9)
    ts_after = int((base + timedelta(minutes=2)).timestamp() * 1e9)
    store.write_book_snapshot(_make_snapshot(ts_before))
    store.write_book_snapshot(_make_snapshot(ts_after))
    store.close()

    files = day_parquet_files(tmp_path / "book_snapshots" / "2026-05-18")
    assert [f.parent.name for f in files] == ["14", "15"]


def test_day_roll_creates_separate_directories(tmp_path: Path):
    store = ParquetStore(tmp_path)
    base = datetime(2026, 5, 18, 23, 59, 0, tzinfo=timezone.utc)
    ts_before = int(base.timestamp() * 1e9)
    ts_after = int((base + timedelta(minutes=2)).timestamp() * 1e9)
    store.write_trade(_make_trade(ts_before, agg_id=1))
    store.write_trade(_make_trade(ts_after, agg_id=2))
    store.close()

    dirs = sorted((tmp_path / "trades").iterdir())
    assert [d.name for d in dirs] == ["2026-05-18", "2026-05-19"]


# --- gap log --------------------------------------------------------------


def test_gap_log_appends_jsonl(tmp_path: Path):
    store = ParquetStore(tmp_path)
    store.write_gap({"reason": "seq_gap:test1", "ts_ns": 1})
    store.write_gap({"reason": "seq_gap:test2", "ts_ns": 2})
    store.close()

    lines = (tmp_path / "_gaps.jsonl").read_text().strip().split("\n")
    assert len(lines) == 2
    assert json.loads(lines[0])["reason"] == "seq_gap:test1"
    assert json.loads(lines[1])["reason"] == "seq_gap:test2"


# --- batched flush --------------------------------------------------------


def test_many_writes_then_close_flushes_all(tmp_path: Path):
    store = ParquetStore(tmp_path)
    base_ts = int(datetime(2026, 5, 18, 10, 0, tzinfo=timezone.utc).timestamp() * 1e9)
    N = 250
    for i in range(N):
        store.write_book_snapshot(_make_snapshot(base_ts + i * 100_000_000, last_update_id=i))
    store.close()

    files = hour_parquet_files(tmp_path / "book_snapshots" / "2026-05-18", "10")
    table = pa.concat_tables([pq.read_table(f) for f in files])
    assert table.num_rows == N
    # Ordering preserved
    ids = table.column("last_update_id").to_pylist()
    assert ids == list(range(N))


# --- crash-safe layout: one immutable part per flush -----------------------
#
# The pre-2026-12 writer held one ParquetWriter open per hour file: a same-hour
# restart truncated that hour, and a hard kill (no close()) left a file with no
# footer. Each flush is now its own atomically-renamed part file.


def _hour_ns(hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 5, 18, hour, minute, tzinfo=timezone.utc).timestamp() * 1e9)


def _all_trade_ids(root: Path, day: str = "2026-05-18") -> list[int]:
    files = day_parquet_files(root / "trades" / day)
    return sorted(i for f in files for i in pq.read_table(f).column("agg_trade_id").to_pylist())


def test_each_flush_writes_a_new_immutable_part(tmp_path: Path):
    store = ParquetStore(tmp_path)
    store.write_trade(_make_trade(_hour_ns(9, 1), agg_id=1))
    store._trade_writer.flush()
    first = hour_parquet_files(tmp_path / "trades" / "2026-05-18", "09")
    first_bytes = first[0].read_bytes()

    store.write_trade(_make_trade(_hour_ns(9, 2), agg_id=2))
    store.close()

    files = hour_parquet_files(tmp_path / "trades" / "2026-05-18", "09")
    assert len(files) == 2
    assert files[0] == first[0] and files[0].read_bytes() == first_bytes  # untouched
    assert _all_trade_ids(tmp_path) == [1, 2]


def test_same_hour_restart_does_not_overwrite_earlier_data(tmp_path: Path):
    s1 = ParquetStore(tmp_path)
    s1.write_trade(_make_trade(_hour_ns(9, 1), agg_id=1))
    s1.close()
    s2 = ParquetStore(tmp_path)  # restart inside the same hour
    s2.write_trade(_make_trade(_hour_ns(9, 30), agg_id=2))
    s2.close()
    assert _all_trade_ids(tmp_path) == [1, 2]


def test_unclosed_store_leaves_only_readable_parts(tmp_path: Path):
    """Simulated hard kill: flushed data is complete parquet without close()."""
    store = ParquetStore(tmp_path)
    store.write_trade(_make_trade(_hour_ns(9, 1), agg_id=1))
    store._trade_writer.flush()
    store.write_trade(_make_trade(_hour_ns(9, 2), agg_id=2))  # buffered, never flushed
    del store

    for f in (tmp_path / "trades").rglob("*.parquet"):
        pq.read_metadata(f)  # raises on a footer-less file
    assert _all_trade_ids(tmp_path) == [1]
    assert not list(tmp_path.rglob("*.tmp"))


def test_readers_ignore_temp_files(tmp_path: Path):
    hour_dir = tmp_path / "trades" / "2026-05-18" / "09"
    hour_dir.mkdir(parents=True)
    (hour_dir / ".part-0000000000000000001.parquet.tmp").write_bytes(b"half-written")
    assert hour_parquet_files(tmp_path / "trades" / "2026-05-18", "09") == []
    assert day_parquet_files(tmp_path / "trades" / "2026-05-18") == []


def test_reader_helpers_merge_legacy_and_part_layouts(tmp_path: Path):
    day = tmp_path / "trades" / "2026-05-18"
    day.mkdir(parents=True)
    legacy = day / "09.parquet"
    pq.write_table(pa.Table.from_pylist(
        [{"exchange_ts_ns": 1, "local_ts_ns": 1, "agg_trade_id": 1, "price": 1.0,
          "size": 1.0, "is_buyer_maker": False}], schema=_trade_schema()), legacy)
    store = ParquetStore(tmp_path)  # new collector resumes mid-hour 09, rolls to 10
    store.write_trade(_make_trade(_hour_ns(9, 40), agg_id=2))
    store.write_trade(_make_trade(_hour_ns(10, 5), agg_id=3))
    store.close()

    files = day_parquet_files(day)
    assert files[0] == legacy  # legacy hour file sorts before that hour's parts
    assert [f.parent.name if f != legacy else "09" for f in files] == ["09", "09", "10"]
    assert hour_parquet_files(day, "09")[0] == legacy
    assert _all_trade_ids(tmp_path) == [1, 2, 3]
    assert day_parquet_files(tmp_path / "trades" / "2026-05-19") == []  # absent day


# --- trade resume checkpoint ------------------------------------------------
#
# The poller's cursor must survive a restart, but must never point past rows
# that are durably on disk (a crash would then skip those trades forever).


def test_trade_checkpoint_tracks_last_flushed_id_across_restarts(tmp_path: Path):
    store = ParquetStore(tmp_path)
    assert store.trade_checkpoint is None
    store.write_trade(_make_trade(_hour_ns(9, 1), agg_id=7))
    store.write_trade(_make_trade(_hour_ns(9, 2), agg_id=8))
    assert store.trade_checkpoint is None  # buffered only: nothing durable yet
    store.close()
    assert store.trade_checkpoint == 8
    assert ParquetStore(tmp_path).trade_checkpoint == 8
    assert load_trade_checkpoint(tmp_path) == 8


def test_checkpoint_not_advanced_when_crash_before_part_is_published(tmp_path, monkeypatch):
    import collector.storage as storage

    store = ParquetStore(tmp_path)
    store.write_trade(_make_trade(_hour_ns(9, 1), agg_id=1))
    store._trade_writer.flush()

    real = storage._replace_durably

    def crash_on_part(tmp, final, dirs):
        if final.name.startswith(storage.PART_PREFIX):
            raise OSError("simulated power loss before rename")
        return real(tmp, final, dirs)

    monkeypatch.setattr(storage, "_replace_durably", crash_on_part)
    store.write_trade(_make_trade(_hour_ns(9, 2), agg_id=2))
    with pytest.raises(OSError):
        store._trade_writer.flush()

    assert load_trade_checkpoint(tmp_path) == 1  # id 2 never reached disk
    assert _all_trade_ids(tmp_path) == [1]


def test_checkpoint_survives_moving_the_data_root(tmp_path: Path):
    store = ParquetStore(tmp_path / "a")
    store.write_trade(_make_trade(_hour_ns(9, 1), agg_id=5))
    store.close()
    (tmp_path / "a").rename(tmp_path / "b")
    assert load_trade_checkpoint(tmp_path / "b") == 5


def test_corrupt_checkpoint_fails_loudly(tmp_path: Path):
    (tmp_path / "_trades_checkpoint.json").write_text("{not json")
    with pytest.raises(RuntimeError, match="checkpoint"):
        ParquetStore(tmp_path)
