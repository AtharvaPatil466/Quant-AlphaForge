#!/usr/bin/env python3
"""Collector liveness probe: the container HEALTHCHECK, which drives restarts.

Answers one question: is the collector still landing parquet for BOTH streams?
Data *quality* (hour-bucket gaps, gap-event churn) is `collector.health_check`,
which only alerts (via deploy/deadman.py) and must never restart the container:
a fresh host fails its 24h gap budget for ~22h by construction.

Layout-agnostic: newest non-hidden, non-temp `*.parquet` anywhere under each
stream root, so it works for `<day>/<HH>.parquet` and `<day>/<HH>/part-<ns>.parquet`.
Stdlib only, so the host-side deadman.py can import it too.

Exit 0 = alive, 1 = unhealthy (one line per problem on stdout, kept by `docker inspect`).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

STREAMS = ("book_snapshots", "trades")
MAX_AGE_S = 300   # 10x the collector's 30 s flush interval (storage.FLUSH_INTERVAL_SECONDS)
RECENT_DIRS = 2   # top-level day dirs scanned per stream


def _is_data_file(name: str) -> bool:
    return name.endswith(".parquet") and not name.startswith(".")


def newest_mtime(root: Path, recent_dirs: int = RECENT_DIRS) -> float | None:
    """Newest mtime of a data parquet under `root`, or None if there is none.

    ponytail: only the `recent_dirs` lexically-last top-level dirs are walked.
    Both layouts put a YYYY-MM-DD dir first, which sorts chronologically, so a
    probe costs ~2 days of files instead of all history (the per-flush layout
    is ~2,880 files/day/stream). If a layout ever drops the day dir, widen this.
    """
    try:
        tops = sorted(e.name for e in os.scandir(root)
                      if e.is_dir() and not e.name.startswith("."))
    except FileNotFoundError:
        return None
    newest = None
    for top in tops[-recent_dirs:]:
        for dirpath, dirnames, filenames in os.walk(root / top):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filter(_is_data_file, filenames):
                try:
                    mtime = os.stat(os.path.join(dirpath, name)).st_mtime
                except FileNotFoundError:   # renamed/removed mid-walk
                    continue
                newest = mtime if newest is None else max(newest, mtime)
    return newest


def stale_streams(data_root: Path, max_age_s: float, now: float) -> dict[str, str]:
    """{stream: reason} for every stream with no parquet newer than `max_age_s`."""
    problems = {}
    for stream in STREAMS:
        mtime = newest_mtime(data_root / stream)
        if mtime is None:
            problems[stream] = f"no parquet under {data_root / stream}"
        elif now - mtime > max_age_s:
            problems[stream] = (f"newest parquet is {(now - mtime) / 60:.0f} min old "
                                f"(limit {max_age_s / 60:g} min)")
    return problems


def pid1_problem() -> str | None:
    """In-container process sanity: PID 1 is the collector and not stopped/zombie.

    Mostly redundant with the freshness check (a wedged process stops writing),
    but it names the cause when someone runs the image with a different command.
    """
    try:
        cmdline = Path("/proc/1/cmdline").read_bytes().replace(b"\0", b" ").decode()
        state = Path("/proc/1/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError) as e:
        return f"cannot read /proc/1: {e}"
    if "collector.run_collector" not in cmdline:
        return f"PID 1 is not the collector: {cmdline.strip()!r}"
    if state in ("Z", "T", "t"):
        return f"PID 1 is in state {state}"
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Collector liveness probe (container HEALTHCHECK).")
    p.add_argument("--data-root", type=Path, default=Path("data"))
    p.add_argument("--max-age", type=float, metavar="SECONDS",
                   default=float(os.environ.get("LIVENESS_MAX_AGE_S", MAX_AGE_S)))
    p.add_argument("--pid1", action="store_true",
                   help="also require PID 1 to be a running collector (in-container only)")
    args = p.parse_args(argv)

    problems = stale_streams(args.data_root, args.max_age, time.time())
    if args.pid1 and (proc := pid1_problem()):
        problems["process"] = proc
    for key, reason in problems.items():
        print(f"UNHEALTHY {key}: {reason}")
    if not problems:
        print("OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
