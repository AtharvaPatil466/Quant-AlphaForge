"""Daily maintenance of the collector data root: hour compaction + temp cleanup.

    python -m collector.compact --data-root data [--min-age-hours 2] [--tmp-max-age-hours 1]

COMPACTION. The collector writes one immutable ``part-<ns>.parquet`` per flush
(~120 per hour per table). For every hour that ended at least ``min-age`` ago,
the hour's visible files (``storage.hour_parquet_files``: legacy file + parts,
or a previous compact + later parts) are concatenated in write order into
``<HH>/compact-<N>.parquet``, N = the newest ns they cover, then the covered
files are deleted. Crash safety, step by step:

  1. write ``.compact-<N>.parquet.tmp``, fsync, set its mtime to the newest
     source mtime (liveness / dead-man checks key off mtime, so compaction must
     not look like fresh data), ``os.replace`` to the final name, fsync the dir;
  2. delete the covered parts / older compacts / legacy file.

A kill after 1 leaves covered files on disk, but readers skip anything a compact
covers, so no row is ever visible twice; the next run finishes step 2. A part
written into the hour after compaction (ns > N) stays visible and is folded in
by the next run. Hours holding only a legacy file are already one file and are
left alone. Nothing writes a legacy hour file into an hour that already has data
(binance_vision's skip-existing check goes through hour_parquet_files).

TEMP CLEANUP. A kill mid-flush can leave a hidden ``.<name>.tmp``. Readers never
see them; this deletes those older than ``tmp-max-age`` (a live flush's temp
file exists for milliseconds, so the age bound keeps it safe while running).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pyarrow as pa
import pyarrow.parquet as pq

from .storage import (
    COMPACT_PREFIX,
    PART_PREFIX,
    TMP_SUFFIX,
    _durable_write,
    _fsync_dir,
    _replace_durably,
    _tmp_path,
    hour_parquet_files,
    latest_compact,
    name_ns,
)

__all__ = ["COMPACT_PREFIX", "CompactReport", "compact_finished_hours", "compact_hour",
           "main", "remove_stale_tmp", "remove_superseded"]

log = logging.getLogger(__name__)

TABLES = ("book_snapshots", "trades")
DEFAULT_MIN_AGE_HOURS = 2.0
DEFAULT_TMP_MAX_AGE_HOURS = 1.0
NS_PER_S = 1_000_000_000
HOUR_NS = 3600 * NS_PER_S


@dataclass(frozen=True)
class CompactReport:
    compacted: list[Path] = field(default_factory=list)
    failed: list[tuple[Path, str]] = field(default_factory=list)


def _covered_ns(path: Path) -> int:
    """Newest part ns a file stands for; a legacy hour file predates all parts."""
    return name_ns(path) if path.name.startswith((PART_PREFIX, COMPACT_PREFIX)) else 0


def remove_superseded(day_dir: Path, hour: str) -> None:
    """Delete everything the hour's latest compact covers (step 2 above)."""
    hour_dir = day_dir / hour
    keep = latest_compact(hour_dir)
    if keep is None:
        return
    covered = name_ns(keep)
    doomed = [p for p in hour_dir.glob("*.parquet")
              if p != keep and p.name.startswith((PART_PREFIX, COMPACT_PREFIX))
              and name_ns(p) <= covered]
    legacy = day_dir / f"{hour}.parquet"
    if legacy.is_file():
        doomed.append(legacy)
    for p in doomed:
        p.unlink()
    if doomed:
        _fsync_dir(hour_dir)
        _fsync_dir(day_dir)


def compact_hour(day_dir: Path, hour: str) -> Optional[Path]:
    """Fold one hour into a single compact file; return it, or None if the hour
    was already a single file (finishing any interrupted cleanup)."""
    hour_dir = day_dir / hour
    visible = hour_parquet_files(day_dir, hour)
    if not any(f.name.startswith(PART_PREFIX) for f in visible):
        remove_superseded(day_dir, hour)
        return None
    final = hour_dir / f"{COMPACT_PREFIX}{max(_covered_ns(f) for f in visible):019d}.parquet"
    table = pa.concat_tables([pq.read_table(f) for f in visible])
    newest_mtime = max(f.stat().st_mtime for f in visible)
    tmp = _tmp_path(final)
    _durable_write(tmp, lambda f: pq.write_table(table, f, compression="zstd"))
    os.utime(tmp, (newest_mtime, newest_mtime))
    _replace_durably(tmp, final, [hour_dir])
    remove_superseded(day_dir, hour)
    return final


def _hour_start_ns(day: str, hour: str) -> Optional[int]:
    try:
        start = datetime.strptime(f"{day} {hour}", "%Y-%m-%d %H").replace(tzinfo=timezone.utc)
    except ValueError:
        return None  # not a <YYYY-MM-DD>/<HH> bucket
    return int(start.timestamp()) * NS_PER_S


def compact_finished_hours(root: Path, now_ns: int,
                           min_age_s: float = DEFAULT_MIN_AGE_HOURS * 3600) -> CompactReport:
    """Compact every hour bucket that ended at least ``min_age_s`` before ``now_ns``.
    A failing hour is logged and reported; the others still run."""
    report = CompactReport()
    cutoff_ns = now_ns - int(min_age_s * NS_PER_S)
    for table in TABLES:
        table_root = Path(root) / table
        if not table_root.is_dir():
            continue
        for day_dir in sorted(p for p in table_root.iterdir() if p.is_dir()):
            for hour_dir in sorted(p for p in day_dir.iterdir() if p.is_dir()):
                start_ns = _hour_start_ns(day_dir.name, hour_dir.name)
                if start_ns is None or start_ns + HOUR_NS > cutoff_ns:
                    continue
                try:
                    out = compact_hour(day_dir, hour_dir.name)
                except Exception as e:  # noqa: BLE001 -- reported, never swallowed
                    log.exception("compaction failed for %s", hour_dir)
                    report.failed.append((hour_dir, repr(e)))
                    continue
                if out is not None:
                    report.compacted.append(out)
    return report


def remove_stale_tmp(root: Path, max_age_s: float = DEFAULT_TMP_MAX_AGE_HOURS * 3600,
                     now_s: Optional[float] = None) -> list[Path]:
    """Delete hidden ``.<name>.tmp`` files older than ``max_age_s``; return them."""
    now_s = time.time() if now_s is None else now_s
    removed = []
    for p in Path(root).rglob(f"*{TMP_SUFFIX}"):
        if not p.name.startswith("."):
            continue
        try:
            age_s = now_s - p.stat().st_mtime
        except FileNotFoundError:
            continue  # renamed into place / removed since the walk saw it
        if age_s > max_age_s and p.is_file():
            p.unlink(missing_ok=True)
            removed.append(p)
    return removed


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data-root", type=Path, required=True)
    ap.add_argument("--min-age-hours", type=float, default=DEFAULT_MIN_AGE_HOURS,
                    help="only compact hours that ended at least this long ago")
    ap.add_argument("--tmp-max-age-hours", type=float, default=DEFAULT_TMP_MAX_AGE_HOURS)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not args.data_root.is_dir():
        log.error("data root %s does not exist", args.data_root)
        return 2
    removed = remove_stale_tmp(args.data_root, args.tmp_max_age_hours * 3600)
    report = compact_finished_hours(args.data_root, time.time_ns(), args.min_age_hours * 3600)
    log.info("removed %d stale temp files; compacted %d hours; %d failed",
             len(removed), len(report.compacted), len(report.failed))
    for hour_dir, err in report.failed:
        log.error("FAILED %s: %s", hour_dir, err)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
