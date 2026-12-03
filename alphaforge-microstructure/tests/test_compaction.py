"""Daily compaction of per-flush parts + stale temp-file cleanup.

Invariant under test: at every instant -- before, during (crash), and after
compaction -- the readers (hour_parquet_files / day_parquet_files) see every
row exactly once, in write order, and the trade checkpoint still resumes
exactly after the last row on disk.
"""
from __future__ import annotations

import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from collector import compact, storage
from collector.binance_ws import TradeEvent
from collector.book import BookSnapshot
from collector.health_check import _scan_rows
from collector.storage import ParquetStore, hour_parquet_files, load_trade_checkpoint

HOUR = datetime(2026, 11, 1, 10, tzinfo=timezone.utc)
HOUR_NS = int(HOUR.timestamp()) * 1_000_000_000
DAY, HH = "2026-11-01", "10"
LONG_AFTER_NS = HOUR_NS + 3 * 3600 * 1_000_000_000


def _trade(i: int) -> TradeEvent:
    ts = HOUR_NS + i * 1_000_000
    return TradeEvent(exchange_ts_ns=ts, local_ts_ns=ts + 500, agg_trade_id=i,
                      price=50_000.0 + i, size=0.1, is_buyer_maker=bool(i % 2))


def _snap(i: int) -> BookSnapshot:
    ts = HOUR_NS + i * 1_000_000
    return BookSnapshot(exchange_ts_ns=ts, local_ts_ns=ts + 1_000, last_update_id=i,
                        bids=[(99.0, 1.0)], asks=[(101.0, 1.0)])


@pytest.fixture()
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A store with one part per row: 5 trade parts + 3 book parts in HOUR."""
    monkeypatch.setattr(storage, "FLUSH_INTERVAL_SECONDS", 0)
    store = ParquetStore(tmp_path)
    for i in range(1, 6):
        store.write_trade(_trade(i))
    for i in range(1, 4):
        store.write_book_snapshot(_snap(i))
    store.close()
    return tmp_path


def _rows(root: Path, table: str) -> list[dict]:
    """Visible rows in read order; NaN (empty book levels) -> None so == works."""
    files = hour_parquet_files(root / table / DAY, HH)
    rows = pa.concat_tables([pq.read_table(f) for f in files]).to_pylist() if files else []
    return [{k: None if v != v else v for k, v in r.items()} for r in rows]


def _files(root: Path, table: str) -> list[str]:
    hour_dir = root / table / DAY / HH
    return sorted(p.name for p in hour_dir.iterdir() if p.suffix == ".parquet")


def test_finished_hour_becomes_one_file_with_identical_rows(root: Path) -> None:
    before = {t: _rows(root, t) for t in ("trades", "book_snapshots")}
    assert len(_files(root, "trades")) == 5 and len(_files(root, "book_snapshots")) == 3

    report = compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)

    assert len(report.compacted) == 2 and not report.failed
    for table in ("trades", "book_snapshots"):
        files = _files(root, table)
        assert len(files) == 1 and files[0].startswith(compact.COMPACT_PREFIX)
        assert _rows(root, table) == before[table]  # same rows, same order
    assert [r["agg_trade_id"] for r in _rows(root, "trades")] == [1, 2, 3, 4, 5]


def test_recent_hour_is_left_alone(root: Path) -> None:
    report = compact.compact_finished_hours(root, now_ns=HOUR_NS + 3600 * 1_000_000_000)
    assert report.compacted == [] and len(_files(root, "trades")) == 5


def test_second_run_is_a_no_op(root: Path) -> None:
    compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    files = _files(root, "trades")
    report = compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    assert report.compacted == [] and _files(root, "trades") == files


def test_crash_after_publish_before_delete_is_still_exactly_once(
        root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _rows(root, "trades")

    def crash(*_args: object) -> None:
        raise OSError("killed between publish and delete")

    monkeypatch.setattr(compact, "remove_superseded", crash)
    report = compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    assert report.failed  # the crash is reported, not swallowed
    assert len(_files(root, "trades")) == 6  # compact + 5 covered parts on disk
    assert _rows(root, "trades") == before  # ...but readers see each row once
    assert _scan_rows(root / "trades") == 5

    monkeypatch.undo()
    compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)  # rerun cleans up
    assert len(_files(root, "trades")) == 1 and _rows(root, "trades") == before


def test_legacy_hour_file_is_folded_in_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage, "FLUSH_INTERVAL_SECONDS", 0)
    day_dir = tmp_path / "trades" / DAY
    day_dir.mkdir(parents=True)
    legacy = pa.Table.from_pylist([asdict(_trade(0))], schema=storage._trade_schema())
    pq.write_table(legacy, day_dir / f"{HH}.parquet")
    store = ParquetStore(tmp_path)
    store.write_trade(_trade(1))
    store.close()

    compact.compact_finished_hours(tmp_path, now_ns=LONG_AFTER_NS)

    assert not (day_dir / f"{HH}.parquet").exists()
    assert [r["agg_trade_id"] for r in _rows(tmp_path, "trades")] == [0, 1]


def test_legacy_only_hour_is_not_rewritten(tmp_path: Path) -> None:
    day_dir = tmp_path / "trades" / DAY
    day_dir.mkdir(parents=True)
    legacy = day_dir / f"{HH}.parquet"
    pq.write_table(pa.Table.from_pylist([asdict(_trade(0))], schema=storage._trade_schema()), legacy)
    report = compact.compact_finished_hours(tmp_path, now_ns=LONG_AFTER_NS)
    assert report.compacted == [] and legacy.exists()


def test_compact_keeps_newest_source_mtime(root: Path) -> None:
    # Liveness/dead-man checks key off mtime: compaction must not look like fresh data.
    hour_dir = root / "trades" / DAY / HH
    newest = max(p.stat().st_mtime for p in hour_dir.glob("part-*.parquet"))
    for p in hour_dir.glob("part-*.parquet"):
        os.utime(p, (newest - 7200, newest - 7200))
    compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    (only,) = hour_dir.glob("*.parquet")
    assert only.stat().st_mtime == pytest.approx(newest - 7200, abs=1)


def test_part_written_after_compaction_stays_visible(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    monkeypatch.setattr(storage, "FLUSH_INTERVAL_SECONDS", 0)
    store = ParquetStore(root)
    store.write_trade(_trade(6))  # late row into the compacted hour
    store.close()
    assert [r["agg_trade_id"] for r in _rows(root, "trades")] == [1, 2, 3, 4, 5, 6]


def test_checkpoint_survives_compaction_of_its_pending_part(root: Path) -> None:
    assert load_trade_checkpoint(root) == 5  # pending_part = the last trade part
    compact.compact_finished_hours(root, now_ns=LONG_AFTER_NS)
    # The pending part is gone from disk but its rows are in the compact file:
    # resuming at committed_through (4) would re-fetch and duplicate trade 5.
    assert load_trade_checkpoint(root) == 5


def _touch(path: Path, age_s: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"partial")
    t = path.stat().st_mtime - age_s
    os.utime(path, (t, t))


def test_stale_tmp_removed_fresh_tmp_and_data_kept(root: Path) -> None:
    hour_dir = root / "trades" / DAY / HH
    stale = [hour_dir / ".part-1.parquet.tmp", root / "._trades_checkpoint.json.tmp",
             hour_dir / ".compact-1.parquet.tmp"]
    fresh = root / "book_snapshots" / DAY / HH / ".part-2.parquet.tmp"
    for p in stale:
        _touch(p, 2 * 3600)
    _touch(fresh, 10)
    data_before = sorted(p.name for p in root.rglob("*.parquet"))

    removed = compact.remove_stale_tmp(root, max_age_s=3600)

    assert sorted(removed) == sorted(stale)
    assert fresh.exists() and not any(p.exists() for p in stale)
    assert sorted(p.name for p in root.rglob("*.parquet")) == data_before


def test_cli_compacts_and_cleans(root: Path) -> None:
    stale = root / "trades" / DAY / HH / ".part-9.parquet.tmp"
    _touch(stale, 2 * 3600)
    # HOUR is weeks in the past relative to the wall clock, so it is "finished".
    assert compact.main(["--data-root", str(root)]) == 0
    assert len(_files(root, "trades")) == 1 and not stale.exists()
