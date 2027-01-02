"""Forward v2 deploy wiring stays inactive until registration, and works when switched on.

Same approach as test_deploy_appendix.py: the wrapper runs from a temp project
dir against a stub interpreter. backup_journal.sh runs from a temp deploy dir
against a stub rclone that copies to a local destination.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.test_deploy_appendix import CRONTAB, ROOT, _calls, _run, deadman, project  # noqa: F401

DEPLOY_MD = ROOT / "deploy" / "DEPLOY.md"
RULE = ROOT / "research" / "forward_v2_rule.json"

RCLONE = """#!/bin/sh
case "$1" in
  copyto) mkdir -p "$(dirname "$3")" && cp "$2" "$3" ;;
  cat) if [ -n "${RCLONE_BREAK:-}" ]; then head -n 1 "$2"; else cat "$2"; fi ;;
  *) exit 9 ;;
esac
"""


def _log(project: Path, cmd: str) -> str:
    return next((project / "data" / "paper" / "logs").glob(f"{cmd}-*.log")).read_text()


@pytest.mark.parametrize("cmd, sub", [("v2-place", "place"), ("v2-reconcile", "reconcile")])
def test_v2_commands_run_forward_v2_and_pass_its_exit_status(project: Path, cmd: str, sub: str) -> None:
    assert _run(project, cmd, STUB_RC="2") == 2
    assert _calls(project) == [f"{project.resolve()}|-m research.forward_v2 --output-root data {sub}"]
    assert re.search(rf"END {cmd}\s+exit=2$", _log(project, cmd), re.MULTILINE)


def test_v2_commands_wait_on_the_shared_lock(project: Path) -> None:
    (project / "data" / "paper" / ".paper_trader.lock").mkdir(parents=True)
    assert _run(project, "v2-place", PAPER_TRADER_LOCK_WAIT_SECS="1") == 0
    assert _calls(project) == []
    assert "SKIP v2-place" in _log(project, "v2-place")


def test_deadman_checks_v2_only_with_the_flag(project: Path) -> None:
    env = {"PAPER_DIR": str(project / "data" / "paper")}
    flagged = {**env, "DEADMAN_V2": "1"}
    assert _run(project, "appendix") == 0
    assert deadman.checks(env, time.time()) == {}          # default: no v2 keys
    assert deadman.checks({**env, "DEADMAN_V2": "0"}, time.time()) == {}
    assert set(deadman.checks(flagged, time.time())) == {"v2_place", "v2_reconcile"}
    assert _run(project, "v2-place", STUB_RC="2") == 2     # unregistered place is not a success
    assert _run(project, "v2-reconcile") == 0
    assert set(deadman.checks(flagged, time.time())) == {"v2_place"}
    assert _run(project, "v2-place") == 0
    assert deadman.checks(flagged, time.time()) == {}


def test_crontab_has_no_v2_lines_and_deploy_md_gives_them() -> None:
    jobs = [line for line in CRONTAB.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]
    assert not [line for line in jobs if re.search(r"v2-(place|reconcile)|forward_v2", line)], jobs
    section = DEPLOY_MD.read_text().split("## Forward v2 (after registration)", 1)[1].split("\n## ", 1)[0]
    cron = [line.strip() for line in section.splitlines() if line.strip()[:1].isdigit()]
    place = [line for line in cron if "docker compose run --rm papertrader v2-place " in line]
    reconcile = [line for line in cron if "docker compose run --rm papertrader v2-reconcile " in line]
    assert len(place) == len(reconcile) == 1 == len(cron) - 1, cron
    assert len(place[0].split()[1].split(",")) == json.loads(RULE.read_text())["sweeps_per_day"]


@pytest.fixture()
def backup(tmp_path: Path):
    (tmp_path / "deploy").mkdir()
    shutil.copy(ROOT / "deploy" / "backup_journal.sh", tmp_path / "deploy")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "rclone").write_text(RCLONE)
    (bin_dir / "rclone").chmod(0o755)

    def run(**extra: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("JOURNAL", "V2_JOURNAL")}
        env.update(PATH=f"{bin_dir}:{os.environ['PATH']}", BACKUP_DEST=str(tmp_path / "dest"), **extra)
        return subprocess.run(["sh", str(tmp_path / "deploy" / "backup_journal.sh")], env=env,
                              capture_output=True, text=True, timeout=30, check=False)

    return tmp_path, run


def _write(path: Path, n_lines: int) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f'{{"line":{i}}}\n' for i in range(n_lines)))
    return path.read_text()


def test_backup_copies_and_verifies_both_journals(backup) -> None:
    root, run = backup
    appendix = _write(root / "data" / "v0_appendix" / "settlements.jsonl", 2)
    journal = _write(root / "data" / "forward_v2" / "journal.jsonl", 3)
    result = run()
    assert result.returncode == 0, result.stderr
    assert [p.read_text() for p in (root / "dest").glob("v0-appendix-*.jsonl")] == [appendix]
    assert [p.read_text() for p in (root / "dest").glob("forward-v2-*.jsonl")] == [journal]
    assert result.stdout.count(" ok ") == 2


def test_v2_journal_is_skipped_until_it_exists_and_does_not_depend_on_the_appendix(backup) -> None:
    root, run = backup
    result = run()
    assert result.returncode == 1                          # no appendix settlement yet, as before
    assert "skip: no forward v2 journal yet" in result.stdout
    _write(root / "data" / "forward_v2" / "journal.jsonl", 1)
    result = run()
    assert result.returncode == 1 and "journal missing or empty" in result.stderr
    assert len(list((root / "dest").glob("forward-v2-*.jsonl"))) == 1


def test_a_readback_that_differs_fails_the_backup(backup) -> None:
    root, run = backup
    _write(root / "data" / "v0_appendix" / "settlements.jsonl", 2)
    _write(root / "data" / "forward_v2" / "journal.jsonl", 2)
    result = run(RCLONE_BREAK="1")
    assert result.returncode == 1
    assert result.stderr.count("VERIFY FAILED") == 2
