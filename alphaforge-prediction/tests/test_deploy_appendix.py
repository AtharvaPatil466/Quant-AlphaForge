"""The VPS deploy runs only the v0 settlements-only appendix, and its dead-man sees failures.

run_paper_trader.sh is copied into a temp project dir (it resolves its project
root from its own location) and run against a stub interpreter that records its
arguments and exits with STUB_RC. deploy/deadman.py then reads the wrapper's
logs, so a run that exits 1 (API rate-limited or unreachable) is checked end to
end, not just in the dead-man's self-test.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_paper_trader.sh"
CRONTAB = ROOT / "deploy" / "crontab"

STUB = """#!/bin/bash
echo "$PWD|$*" >> "$STUB_EVENTS"
exit "${STUB_RC:-0}"
"""


def _load_deadman():
    spec = importlib.util.spec_from_file_location("deadman", ROOT / "deploy" / "deadman.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deadman = _load_deadman()


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "run_paper_trader.sh")
    stub = tmp_path / "fake_python"
    stub.write_text(STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def _run(project: Path, cmd: str, **extra: str) -> int:
    env = {**os.environ,
           "PAPER_TRADER_PYTHON": str(project / "fake_python"),
           "STUB_EVENTS": str(project / "events.log"),
           "PAPER_TRADER_LOCK_POLL_SECS": "0.2",
           **extra}
    script = project / "scripts" / "run_paper_trader.sh"
    return subprocess.run(["bash", str(script), cmd], check=False, env=env, timeout=30).returncode


def _calls(project: Path) -> list[str]:
    path = project / "events.log"
    return path.read_text().splitlines() if path.exists() else []


def _log(project: Path) -> str:
    return next((project / "data" / "paper" / "logs").glob("appendix-*.log")).read_text()


def _deadman_problems(project: Path) -> dict[str, str]:
    return deadman.checks({"PAPER_DIR": str(project / "data" / "paper")}, time.time())


def test_appendix_runs_the_v0_appendix_reconcile_and_counts_as_healthy(project: Path) -> None:
    assert _run(project, "appendix") == 0
    assert _calls(project) == [f"{project.resolve()}|-m research.v0_appendix reconcile --output-root data"]
    assert re.search(r"END appendix\s+exit=0$", _log(project), re.MULTILINE)
    assert _deadman_problems(project) == {}


def test_appendix_stopped_by_unreachable_api_exits_1_and_alerts(project: Path) -> None:
    assert _run(project, "appendix", STUB_RC="1") == 1
    assert re.search(r"END appendix\s+exit=1$", _log(project), re.MULTILINE)
    assert set(_deadman_problems(project)) == {"appendix"}


def test_appendix_waits_on_the_shared_lock_and_a_skip_is_not_healthy(project: Path) -> None:
    (project / "data" / "paper" / ".paper_trader.lock").mkdir(parents=True)
    assert _run(project, "appendix", PAPER_TRADER_LOCK_WAIT_SECS="1") == 0
    assert _calls(project) == []  # harness never ran
    assert "SKIP appendix" in _log(project)
    assert set(_deadman_problems(project)) == {"appendix"}


def test_retired_command_successes_do_not_satisfy_the_deadman(project: Path) -> None:
    assert _run(project, "reconcile") == 0
    assert _calls(project)[-1].endswith(" reconcile")
    assert set(_deadman_problems(project)) == {"appendix"}


def test_unknown_command_is_rejected(project: Path) -> None:
    assert _run(project, "bogus") == 2
    assert _calls(project) == []


def test_crontab_schedules_only_the_appendix() -> None:
    jobs = [line for line in CRONTAB.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#") and "=" not in line.split()[0]]
    retired = re.compile(r"papertrader\s+(place|reconcile)\b|research\.(paper_trader|weekly_digest|forward_v1)")
    assert not [line for line in jobs if retired.search(line)], jobs
    assert sum("docker compose run --rm papertrader appendix" in line for line in jobs) == 1, jobs
    assert sum("deadman.py" in line for line in jobs) == 1, jobs


def test_deadman_self_test_passes() -> None:
    assert deadman.main(["--self-test"]) == 0
