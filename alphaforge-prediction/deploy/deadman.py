#!/usr/bin/env python3
"""Dead-man alert for the Kalshi paper jobs. Host cron, every 30 min.

Alerts (Telegram or SMTP, see ops.env.example) when:
  appendix   no successful run (`END appendix exit=0` in data/paper/logs/appendix-*.log)
             for DEADMAN_APPENDIX_HOURS (default 49: the daily 23:30 run plus one
             failed run). A run that stopped because the API was rate-limited or
             unreachable ends `exit=1`, and a lock SKIP writes no END line, so
             neither counts as a success.
  v2_place / v2_reconcile   the same for the wrapper's `v2-place` / `v2-reconcile`
             (data/paper/logs/v2-place-*.log, v2-reconcile-*.log), within
             DEADMAN_V2_PLACE_HOURS (default 17: 3 runs a day plus one failed run)
             and DEADMAN_V2_RECONCILE_HOURS (default 49). Checked only when
             DEADMAN_V2=1, which is set when forward v2's cron lines go in. An
             unregistered `v2-place` ends `exit=2` and does not count.

The settlements file itself is not checked: it is written only when an open v0
entry settles, and 528 of the 571 close in 2029 or later, so weeks without a
write are normal.

De-duplicated: one alert when the problem set changes, a reminder every
ALERT_REPEAT_HOURS (default 24) while it persists, one RECOVERED when it clears.
If HEALTHCHECKS_URL is set it is pinged every run, so host death itself alerts.

    deploy/deadman.py              check + notify
    deploy/deadman.py --dry-run    print what would be sent; state untouched
    deploy/deadman.py --self-test  assert the staleness + de-dup logic

Same shape as alphaforge-microstructure/deploy/deadman.py; only checks() differs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import socket
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

JOB = "alphaforge-papertrader"
DEPLOY_DIR = Path(__file__).resolve().parent
# Written by scripts/run_paper_trader.sh at the end of every run.
RUN_END = re.compile(r"^\[(\S+)\] END ([\w-]+)\s+exit=(\d+)")
# (problem key, wrapper command, limit env var, default hours)
JOB_LIMITS = (("appendix", "appendix", "DEADMAN_APPENDIX_HOURS", 49.0),)
V2_JOB_LIMITS = (("v2_place", "v2-place", "DEADMAN_V2_PLACE_HOURS", 17.0),
                 ("v2_reconcile", "v2-reconcile", "DEADMAN_V2_RECONCILE_HOURS", 49.0))


# --- job-specific -------------------------------------------------------------

def job_limits(env: dict[str, str]) -> tuple[tuple[str, str, str, float], ...]:
    return JOB_LIMITS + (V2_JOB_LIMITS if env.get("DEADMAN_V2") == "1" else ())


def last_success(log_dir: Path, jobs=JOB_LIMITS) -> dict[str, float]:
    """{job: epoch of its newest `END <command> exit=0` line} across the wrapper logs.

    ponytail: reads every daily log (~1 KB each, one per job per day); bound it
    to the newest N files if logs are ever kept for years.
    """
    newest: dict[str, float] = {}
    for job, command, _, _ in jobs:
        for log in log_dir.glob(f"{command}-*.log"):
            for line in log.read_text(errors="replace").splitlines():
                m = RUN_END.match(line)
                if m and m.group(2) == command and m.group(3) == "0":
                    ts = datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
                    newest[job] = max(newest.get(job, ts), ts)
    return newest


def checks(env: dict[str, str], now: float) -> dict[str, str]:
    """{problem key: detail}. Keys must be stable across runs (de-dup keys on them)."""
    paper = Path(env.get("PAPER_DIR") or DEPLOY_DIR.parent / "data" / "paper")
    problems = {}
    jobs = job_limits(env)
    ok = last_success(paper / "logs", jobs)
    for job, _, var, default_h in jobs:
        limit_h = float(env.get(var) or default_h)
        if job not in ok:
            problems[job] = f"no successful run on record in {paper / 'logs'}"
        elif now - ok[job] > limit_h * 3600:
            problems[job] = f"last successful run {(now - ok[job]) / 3600:.1f} h ago (limit {limit_h:g} h)"
    return problems


def _job_self_test(now: float) -> None:
    def iso(age_s: float) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - age_s))

    with tempfile.TemporaryDirectory() as d:
        paper = Path(d)
        logs = paper / "logs"
        logs.mkdir()
        env = {"PAPER_DIR": d}
        assert set(checks(env, now)) == {"appendix"}, "empty dir must alert"

        # Retired v0 jobs' successes never stand in for the appendix.
        (logs / "reconcile-20261202.log").write_text(f"[{iso(60)}] END reconcile  exit=0\n")
        (logs / "appendix-20261202.log").write_text(f"[{iso(60)}] END appendix  exit=1\n")
        assert set(checks(env, now)) == {"appendix"}, "exit=1 (API unreachable) is not a success"

        (logs / "appendix-20261129.log").write_text(f"[{iso(60 * 3600)}] END appendix  exit=0\n")
        assert set(checks(env, now)) == {"appendix"}, checks(env, now)   # 60 h > 49 h

        (logs / "appendix-20261201.log").write_text(
            f"[{iso(5 * 3600)}] BEGIN appendix  (host=x pid=1)\n"
            f"[{iso(5 * 3600)}] END appendix  exit=0\n")  # the later failure doesn't hide it
        assert checks(env, now) == {}, checks(env, now)
        assert set(checks({**env, "DEADMAN_APPENDIX_HOURS": "4"}, now)) == {"appendix"}

        # Forward v2 keys only with DEADMAN_V2=1; an unregistered place (exit=2) fails.
        v2 = {**env, "DEADMAN_V2": "1"}
        assert set(checks(v2, now)) == {"v2_place", "v2_reconcile"}, checks(v2, now)
        (logs / "v2-place-20261202.log").write_text(f"[{iso(60)}] END v2-place  exit=2\n")
        (logs / "v2-reconcile-20261202.log").write_text(f"[{iso(60)}] END v2-reconcile  exit=0\n")
        assert checks(env, now) == {}, "v2 checked without DEADMAN_V2=1"
        assert set(checks(v2, now)) == {"v2_place"}, checks(v2, now)
        (logs / "v2-place-20261201.log").write_text(f"[{iso(18 * 3600)}] END v2-place  exit=0\n")
        assert set(checks(v2, now)) == {"v2_place"}, checks(v2, now)   # 18 h > 17 h
        assert checks({**v2, "DEADMAN_V2_PLACE_HOURS": "19"}, now) == {}


# --- shared shape (keep in step with the other deploy dir) -------------------

def load_env(path: Path) -> dict[str, str]:
    """KEY=value lines from ops.env, overridden by the real environment. No expansion."""
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip("'\"")
    return {**env, **os.environ}


def decide(problems: dict[str, str], state: dict, now: float,
           repeat_s: float) -> tuple[str | None, dict]:
    """De-dup. Returns (message to send or None, new state)."""
    keys = sorted(problems)
    if not keys:
        if state.get("keys"):
            return f"RECOVERED: {', '.join(state['keys'])} OK again", {}
        return None, state
    if keys != state.get("keys") or now - state.get("sent_at", 0) >= repeat_s:
        detail = "\n".join(f"- {k}: {problems[k]}" for k in keys)
        return f"ALERT: {', '.join(keys)}\n{detail}", {"keys": keys, "sent_at": now}
    return None, state


def send(env: dict[str, str], subject: str, body: str) -> None:
    """Deliver via ALERT_CHANNEL. Raises on misconfiguration or delivery failure."""
    channel = env.get("ALERT_CHANNEL", "").lower()
    if channel == "telegram":
        data = urllib.parse.urlencode({"chat_id": env["TELEGRAM_CHAT_ID"],
                                       "text": f"{subject}\n{body}"[:4000]}).encode()
        url = f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage"
        with urllib.request.urlopen(url, data=data, timeout=20) as resp:
            resp.read()
    elif channel == "smtp":
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = env.get("SMTP_FROM") or env["SMTP_USER"]
        msg["To"] = env["SMTP_TO"]
        msg.set_content(body)
        port = int(env.get("SMTP_PORT") or 587)
        smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with smtp_cls(env["SMTP_HOST"], port, timeout=30) as s:
            if port != 465:
                s.starttls()
            if env.get("SMTP_USER"):
                s.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        raise ValueError(f"ALERT_CHANNEL must be 'telegram' or 'smtp', got {channel!r}")


def _dedup_self_test(now: float) -> None:
    msg, st = decide({"a": "x"}, {}, now, 3600)
    assert msg and msg.startswith("ALERT") and st == {"keys": ["a"], "sent_at": now}
    assert decide({"a": "detail changed"}, st, now + 60, 3600) == (None, st), "dup not suppressed"
    assert decide({"a": "x"}, st, now + 3600, 3600)[0], "no reminder after repeat window"
    assert decide({"a": "x", "b": "y"}, st, now + 60, 3600)[0], "new problem not alerted"
    msg, st2 = decide({}, st, now + 60, 3600)
    assert msg and msg.startswith("RECOVERED") and st2 == {}
    assert decide({}, {}, now, 3600) == (None, {})


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"Dead-man alert for {JOB}.")
    p.add_argument("--dry-run", action="store_true",
                   help="print the alert instead of sending it; state file untouched")
    p.add_argument("--self-test", action="store_true", help="run the built-in checks and exit")
    p.add_argument("--env-file", type=Path, default=DEPLOY_DIR / "ops.env")
    args = p.parse_args(argv)

    now = time.time()
    if args.self_test:
        _job_self_test(now)
        _dedup_self_test(now)
        print("deadman self-test OK")
        return 0

    env = load_env(args.env_file)
    problems = checks(env, now)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    print(f"{stamp} {'PROBLEM ' + ','.join(sorted(problems)) if problems else 'OK'}")

    if url := env.get("HEALTHCHECKS_URL"):   # host-alive heartbeat, every run
        try:
            urllib.request.urlopen(url, timeout=10).read()
        except OSError as e:
            print(f"  healthchecks ping failed: {e}")

    state_path = Path(env.get("DEADMAN_STATE") or DEPLOY_DIR / ".deadman_state.json")
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    repeat_s = float(env.get("ALERT_REPEAT_HOURS") or 24) * 3600
    message, new_state = decide(problems, state, now, repeat_s)
    if message is None:
        if problems:
            print("  already alerted; suppressed")
        return 1 if problems else 0

    subject = f"[{JOB}@{socket.gethostname()}] {message.splitlines()[0]}"
    if args.dry_run:
        print(f"DRY RUN, would send:\n{subject}\n{message}")
        return 1 if problems else 0
    try:
        send(env, subject, message)
    except (KeyError, ValueError, OSError, smtplib.SMTPException) as e:
        # State not saved, so the next run retries. KeyError = missing config key.
        print(f"  SEND FAILED ({type(e).__name__}: {e}); will retry next run")
        return 2
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(new_state))
    os.replace(tmp, state_path)
    print(f"  sent: {message.splitlines()[0]}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
