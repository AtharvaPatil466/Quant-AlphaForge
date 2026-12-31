"""run_paper_trader.sh must never let `place` and `reconcile` overlap.

On 2026-08-13 a `place` appended 7 entries while `reconcile` held its own lock
and was building the scorecard from an earlier read of the journal, leaving the
scorecard permanently stale (687 vs 694 entries). The wrapper is copied into a
temp project dir (it resolves its project root from its own location) and run
against a stub interpreter that detects concurrent execution.
"""
from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import sys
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

# Stand-in for GNU coreutils `stat`, so the Linux behaviour is tested on macOS
# too: `-c %Y` prints the mtime epoch, and `-f` is --file-system, which prints
# a report instead of failing. The wrapper once tried BSD `stat -f %m` first,
# captured "File: ..." and died under set -u on Linux
# (`line 77: File: unbound variable`).
GNU_STAT = f"""#!/bin/bash
if [ "$1" = -c ] && [ "$2" = %Y ]; then
  exec {shlex.quote(sys.executable)} -c 'import os, sys; print(int(os.stat(sys.argv[1]).st_mtime))' "$3"
fi
echo "  File: \\"${{@: -1}}\\""
echo "    ID: 0        Namelen: 255     Type: ext2/ext3"
"""


# uutils mkdir < 0.11 (Ubuntu 26.04's default coreutils, the CI runners) exits 0
# when it loses a concurrent create race (uutils #13970): two wrappers started
# together both "got" the mkdir lock and overlapped (CI run 52929880604). This
# is that bug made deterministic: a plain `mkdir` of the existing lock succeeds.
# (Lock path only, so the stub's own mkdir overlap marker stays exclusive.)
RACY_MKDIR = """#!/bin/bash
[ "$#" = 1 ] && [ "${1##*/}" = .paper_trader.lock ] && [ -d "$1" ] && exit 0
exec /bin/mkdir "$@"
"""


def _shim(project: Path, env: dict[str, str], name: str, body: str) -> None:
    shim = project / "bin" / name
    shim.parent.mkdir(exist_ok=True)
    shim.write_text(body)
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    env["PATH"] = f"{shim.parent}{os.pathsep}{env['PATH']}"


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


def _assert_ran_one_after_the_other(events: list[str]) -> None:
    assert not [e for e in events if e.startswith("OVERLAP")], events
    # The stub's marker is itself a plain mkdir, so on a racy coreutils it can
    # miss an overlap; the order cannot: start X, end X, start Y, end Y.
    assert [e.split()[0] for e in events] == ["start", "end", "start", "end"], events
    assert events[0].split()[1] == events[1].split()[1], events
    # The loser of the race waited instead of skipping: both commands ran.
    assert sorted(e for e in events if e.startswith("end")) == ["end place", "end reconcile"]


def test_place_and_reconcile_never_overlap_and_both_run(project: Path) -> None:
    env = _env(project)
    procs = [_run(project, "place", env), _run(project, "reconcile", env)]
    assert [p.wait(timeout=30) for p in procs] == [0, 0]
    _assert_ran_one_after_the_other(_events(project))


def test_gives_up_with_skip_when_lock_held_past_wait(project: Path) -> None:
    lock = project / "data" / "paper" / ".paper_trader.lock"
    lock.mkdir(parents=True)
    env = _env(project, PAPER_TRADER_LOCK_WAIT_SECS="1")

    assert _run(project, "reconcile", env).wait(timeout=30) == 0
    assert _events(project) == []  # harness never ran
    log = next((project / "data" / "paper" / "logs").glob("reconcile-*.log")).read_text()
    assert "SKIP reconcile" in log


@pytest.mark.parametrize("gnu_stat", [False, True], ids=["system-stat", "gnu-stat"])
def test_clears_stale_lock(project: Path, gnu_stat: bool) -> None:
    lock = project / "data" / "paper" / ".paper_trader.lock"
    lock.mkdir(parents=True)
    old = 10_000
    os.utime(lock, (lock.stat().st_atime - old, lock.stat().st_mtime - old))
    env = _env(project)
    if gnu_stat:
        _shim(project, env, "stat", GNU_STAT)

    assert _run(project, "place", env).wait(timeout=30) == 0
    assert _events(project)[-1] == "end place"
    assert not lock.exists()  # released on exit


def test_mkdir_that_loses_the_race_still_cannot_double_acquire(project: Path) -> None:
    env = _env(project)
    _shim(project, env, "mkdir", RACY_MKDIR)
    procs = [_run(project, "place", env), _run(project, "reconcile", env)]
    assert [p.wait(timeout=30) for p in procs] == [0, 0]
    _assert_ran_one_after_the_other(_events(project))
    assert not (project / "data" / "paper" / ".paper_trader.lock").exists()


@pytest.mark.parametrize("holder_alive", [True, False], ids=["live-holder", "dead-holder"])
def test_old_lock_is_cleared_only_when_its_holder_is_dead(project: Path, holder_alive: bool) -> None:
    if holder_alive:
        pid = os.getpid()  # this pytest process: alive for the whole test
    else:
        done = subprocess.Popen(["true"])
        done.wait()
        pid = done.pid
    lock = project / "data" / "paper" / ".paper_trader.lock"
    lock.mkdir(parents=True)
    host = subprocess.check_output(["bash", "-c", "echo $HOSTNAME"], text=True).strip()
    old = 10_000
    (lock / "pid").write_text(f"{pid} {int(lock.stat().st_mtime) - old} {host}\n")
    os.utime(lock, (lock.stat().st_atime - old, lock.stat().st_mtime - old))
    env = _env(project, PAPER_TRADER_LOCK_WAIT_SECS="2")

    assert _run(project, "place", env).wait(timeout=30) == 0
    if holder_alive:  # however old, a live holder's lock is never taken
        assert _events(project) == []
        assert (lock / "pid").read_text().split()[0] == str(pid)
    else:
        assert _events(project)[-1] == "end place"
        assert not lock.exists()
