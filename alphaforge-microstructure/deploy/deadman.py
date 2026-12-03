#!/usr/bin/env python3
"""Dead-man alert for the microstructure collector. Host cron, every 15 min.

Alerts (Telegram or SMTP, see ops.env.example) when:
  book / trades  no new parquet for DEADMAN_HOURS (default 1). Liveness
                 restarts fire after ~8 min, so this means restarts aren't fixing it.
  quality        QUALITY_CMD (default: the strict collector.health_check via
                 docker exec) exits >= QUALITY_ALERT_RC (default 2 = CRITICAL).
                 A fresh host trips this once for its first ~22h.

De-duplicated: one alert when the problem set changes, a reminder every
ALERT_REPEAT_HOURS (default 24) while it persists, one RECOVERED when it clears.
If HEALTHCHECKS_URL is set it is pinged every run, so host death itself alerts.

    deploy/deadman.py              check + notify
    deploy/deadman.py --dry-run    print what would be sent; state untouched
    deploy/deadman.py --self-test  assert the staleness + de-dup logic

Same shape as alphaforge-prediction/deploy/deadman.py; only checks() differs.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import smtplib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

from liveness import stale_streams   # sibling file, stdlib only

JOB = "alphaforge-collector"
DEPLOY_DIR = Path(__file__).resolve().parent
DEFAULT_QUALITY_CMD = ("docker exec alphaforge-collector "
                       "python -m collector.health_check --data-root data")


# --- job-specific -------------------------------------------------------------

def checks(env: dict[str, str], now: float) -> dict[str, str]:
    """{problem key: detail}. Keys must be stable across runs (de-dup keys on them)."""
    data_root = Path(env.get("DATA_ROOT") or DEPLOY_DIR.parent / "data")
    max_age_s = float(env.get("DEADMAN_HOURS") or 1) * 3600
    problems = stale_streams(data_root, max_age_s, now)

    cmd = env.get("QUALITY_CMD", DEFAULT_QUALITY_CMD)
    if cmd:
        try:
            r = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as e:
            problems["quality"] = f"could not run {cmd!r}: {e}"
        else:
            if r.returncode >= int(env.get("QUALITY_ALERT_RC") or 2):
                problems["quality"] = f"health_check rc={r.returncode}\n{(r.stdout + r.stderr)[-1500:]}"
    return problems


def _job_self_test(now: float) -> None:
    def touch(root: Path, rel: str, age_s: float) -> None:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        os.utime(p, (now - age_s, now - age_s))

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        env = {"DATA_ROOT": d, "QUALITY_CMD": "", "DEADMAN_HOURS": "1"}
        assert set(checks(env, now)) == {"book_snapshots", "trades"}, "empty root must be stale"
        touch(root, "book_snapshots/2026-12-01/23.parquet", 60)             # old layout, fresh
        touch(root, "trades/2026-12-01/23/part-1.parquet", 2 * 3600)        # new layout, stale
        touch(root, "trades/2026-12-01/23/.part-2.parquet", 0)              # hidden: ignored
        touch(root, "trades/2026-12-01/23/part-3.parquet.tmp", 0)           # temp: ignored
        assert set(checks(env, now)) == {"trades"}, checks(env, now)
        touch(root, "trades/2026-12-02/00/part-4.parquet", 30)              # newest day, fresh
        assert checks(env, now) == {}, checks(env, now)
        assert set(checks({**env, "DEADMAN_HOURS": "0.001"}, now)) == {"book_snapshots", "trades"}

        failing = f"{shlex.quote(sys.executable)} -c 'import sys; sys.exit(2)'"
        assert set(checks({**env, "QUALITY_CMD": failing}, now)) == {"quality"}
        assert checks({**env, "QUALITY_CMD": failing, "QUALITY_ALERT_RC": "3"}, now) == {}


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
