"""run_paper_trader.sh must never let `place` and `reconcile` overlap.

On 2026-08-13 a `place` appended 7 entries while `reconcile` held its own lock
and was building the scorecard from an earlier read of the journal, leaving the
scorecard permanently stale (687 vs 694 entries). The wrapper is copied into a
temp project dir (it resolves its project root from its own location) and run
against a stub interpreter that detects concurrent execution.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_paper_trader.sh"
STUB_RUN_SECS = 1.5

# Stands in for `python -m research.paper_trader ... <cmd>`: the command is the
# last argument. mkdir is atomic, so a second concurrent run sees the marker.
STUB = f"""#!/bin/bash
cmd="${{@: -1}}"
events="$STUB_EVENTS"
mkdir "$events.active" 2>/dev/null || echo "OVERLAP $cmd" >> "$events"
echo "start $cmd" >> "$events"
sleep {STUB_RUN_SECS}
echo "end $cmd" >> "$events"
rmdir "$events.active" 2>/dev/null || true
"""


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "run_paper_trader.sh")
    stub = tmp_path / "fake_python"
    stub.write_text(STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def _env(project: Path, **extra: str) -> dict[str, str]:
    return {
        **os.environ,
        "PAPER_TRADER_PYTHON": str(project / "fake_python"),
        "STUB_EVENTS": str(project / "events.log"),
        "PAPER_TRADER_LOCK_POLL_SECS": "0.2",
        **extra,
    }


def _run(project: Path, cmd: str, env: dict[str, str]) -> subprocess.Popen:
    return subprocess.Popen(["bash", str(project / "scripts" / "run_paper_trader.sh"), cmd], env=env)


def _events(project: Path) -> list[str]:
    path = project / "events.log"
    return path.read_text().splitlines() if path.exists() else []


def test_place_and_reconcile_never_overlap_and_both_run(project: Path) -> None:
    env = _env(project)
    procs = [_run(project, "place", env), _run(project, "reconcile", env)]
    assert [p.wait(timeout=30) for p in procs] == [0, 0]

    events = _events(project)
    assert not [e for e in events if e.startswith("OVERLAP")], events
    # The loser of the race waited instead of skipping: both commands ran.
    assert sorted(e for e in events if e.startswith("end")) == ["end place", "end reconcile"]


def test_gives_up_with_skip_when_lock_held_past_wait(project: Path) -> None:
    lock = project / "data" / "paper" / ".paper_trader.lock"
    lock.mkdir(parents=True)
    env = _env(project, PAPER_TRADER_LOCK_WAIT_SECS="1")

    assert _run(project, "reconcile", env).wait(timeout=30) == 0
    assert _events(project) == []  # harness never ran
    log = next((project / "data" / "paper" / "logs").glob("reconcile-*.log")).read_text()
    assert "SKIP reconcile" in log


def test_clears_stale_lock(project: Path) -> None:
    lock = project / "data" / "paper" / ".paper_trader.lock"
    lock.mkdir(parents=True)
    old = 10_000
    os.utime(lock, (lock.stat().st_atime - old, lock.stat().st_mtime - old))

    assert _run(project, "place", _env(project)).wait(timeout=30) == 0
    assert _events(project)[-1] == "end place"
    assert not lock.exists()  # released on exit
