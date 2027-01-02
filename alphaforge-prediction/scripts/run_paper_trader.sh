#!/bin/bash
#
# run_paper_trader.sh — robust wrapper that runs substrate #10's Kalshi paper
# jobs for host cron (deploy/crontab, in the container).
#
# Usage:  run_paper_trader.sh appendix
#         run_paper_trader.sh v2-place       (forward v2; exits 2 until v2 is registered)
#         run_paper_trader.sh v2-reconcile   (forward v2)
#         run_paper_trader.sh place          (retired v0 CLI: exits 2)
#         run_paper_trader.sh reconcile      (retired v0 CLI: exits 2)
#
# It is a READ-ONLY paper sim: no money, no auth, no orders. `appendix` runs
# `research.v0_appendix reconcile`, which settles resolved open v0 entries into
# data/v0_appendix/settlements.jsonl and writes nothing else; it exits 1 when it
# stops early because the API is rate-limited or unreachable. `v2-place` and
# `v2-reconcile` run `research.forward_v2 place` / `reconcile` on
# data/forward_v2/; `v2-place` exits 2 while v2 is unregistered, and both exit 1
# when a pass stops early. `place` and `reconcile` were the v0 harness
# (data/paper/), retired 2026-12-03.
#
# Behaviour:
#   - cd to the sub-project root, resolved from this script's own location
#     (NOT a hardcoded cwd) so the caller's working directory cannot misroute it.
#   - uses the FULL python3.13 path (Homebrew 3.14 has broken pyexpat).
#   - appends timestamped stdout/stderr to data/paper/logs/<cmd>-YYYYMMDD.log.
#   - takes ONE lock (see below) shared by every command, so no two runs
#     overlap. They used to take separate locks: on 2026-08-13 a place
#     appended 7 entries while reconcile was building the scorecard from an
#     earlier read of the journal, leaving it permanently stale (687 vs 694).
#     A run that finds the lock held waits for it (PAPER_TRADER_LOCK_WAIT_SECS,
#     default 1800) rather than skipping, so a reconcile is delayed, not lost.
#   - exits nonzero on any failure.

set -euo pipefail

# ---------------------------------------------------------------------------
# Resolve paths from this script's own location (robust to symlinks / cwd).
# ---------------------------------------------------------------------------
SOURCE="${BASH_SOURCE[0]}"
while [ -h "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ $SOURCE != /* ]] && SOURCE="$DIR/$SOURCE"
done
SCRIPT_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
PROJECT_DIR="$(cd -P "$SCRIPT_DIR/.." >/dev/null 2>&1 && pwd)"

# Full python3.13 interpreter path. Overridable so the Linux/VPS container can
# point at its own interpreter; the default keeps macOS behaviour unchanged
# (Homebrew 3.14 has broken pyexpat, hence the explicit framework path).
PYTHON="${PAPER_TRADER_PYTHON:-/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13}"

# ---------------------------------------------------------------------------
# Validate argument.
# ---------------------------------------------------------------------------
CMD="${1:-}"
case "$CMD" in
  place|reconcile|appendix|v2-place|v2-reconcile) ;;
  *)
    echo "usage: $(basename "$0") {appendix|v2-place|v2-reconcile|place|reconcile}" >&2
    exit 2
    ;;
esac

cd "$PROJECT_DIR"

LOG_DIR="$PROJECT_DIR/data/paper/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/${CMD}-$(date +%Y%m%d).log"

# ---------------------------------------------------------------------------
# One lock for ALL commands: the directory $LOCK_DIR plus a pid file inside it.
# Wait for a held lock; clear it only if its holder is gone and it is >1h old.
#
# mkdir alone is NOT a mutex everywhere: uutils mkdir < 0.11, the default
# coreutils on Ubuntu 26.04 (our CI runners), exits 0 when it loses a concurrent
# create race (uutils #13970), so two runs started together both "got" the lock.
# The pid file decides: bash itself creates it under noclobber (O_CREAT|O_EXCL),
# which no coreutils build can weaken, so exactly one run holds the lock.
# ---------------------------------------------------------------------------
LOCK_DIR="$PROJECT_DIR/data/paper/.paper_trader.lock"
LOCK_PID="$LOCK_DIR/pid"         # "<pid> <epoch> <host>" of the holder
LOCK_CLEAR="$LOCK_DIR/clearing"  # claimed by the one waiter clearing a stale lock
LOCK_WAIT_SECS="${PAPER_TRADER_LOCK_WAIT_SECS:-1800}"
LOCK_POLL_SECS="${PAPER_TRADER_LOCK_POLL_SECS:-5}"
LOCK_STALE_SECS=3600

acquire_lock() {
  mkdir "$LOCK_DIR" 2>/dev/null || return 1
  ( set -C; echo "$$ $(date +%s) $HOSTNAME" > "$LOCK_PID" ) 2>/dev/null
}

# mtime epoch seconds: GNU/Linux `stat -c %Y` FIRST, then BSD/macOS `stat -f %m`.
# Never BSD-first: GNU `stat -f` is --file-system, prints a report starting
# "File:" and that text, not an epoch, gets captured (crashes under set -u).
# BSD `stat -c` is an illegal option and prints nothing to stdout.
lock_dir_mtime() { stat -c %Y "$LOCK_DIR" 2>/dev/null || stat -f %m "$LOCK_DIR" 2>/dev/null; }

# A live holder's lock is never removed: only one waiter may clear a given lock
# (O_EXCL claim inside it), it re-reads the owner under that claim, and the dir
# goes only via rmdir, which fails while any holder's pid file is inside.
clear_stale_lock() {
  local owner pid since host age
  [ -d "$LOCK_DIR" ] || return 0
  owner=$(cat "$LOCK_PID" 2>/dev/null) || owner=""
  read -r pid since host _ <<< "$owner"
  # ponytail: liveness is only checkable on the holder's own host. Each VPS run is
  # its own container (own hostname + PID namespace), so there the 1h age is the
  # only signal, as before.
  [ -n "$pid" ] && [ "$host" = "$HOSTNAME" ] && kill -0 "$pid" 2>/dev/null && return 0
  # No pid file: a crash between mkdir and its write, or a pre-pid-file lock.
  case "$since" in ''|*[!0-9]*) since=$(lock_dir_mtime) || return 0 ;; esac
  case "$since" in ''|*[!0-9]*) return 0 ;; esac
  age=$(( $(date +%s) - since ))
  [ "$age" -gt "$LOCK_STALE_SECS" ] || return 0
  ( set -C; : > "$LOCK_CLEAR" ) 2>/dev/null || return 0
  if [ "$(cat "$LOCK_PID" 2>/dev/null)" = "$owner" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) WARN clearing stale lock (age ${age}s)" >> "$LOG_FILE"
    [ -z "$owner" ] || rm -f "$LOCK_PID"
  fi
  rm -f "$LOCK_CLEAR"
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

mkdir -p "$(dirname "$LOCK_DIR")"
deadline=$(( $(date +%s) + LOCK_WAIT_SECS ))
waited=0
until acquire_lock; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) SKIP ${CMD} lock still held after ${LOCK_WAIT_SECS}s ($LOCK_DIR)" >> "$LOG_FILE"
    exit 0
  fi
  if [ "$waited" -eq 0 ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) WAIT ${CMD} for lock ($LOCK_DIR)" >> "$LOG_FILE"
    waited=1
  fi
  clear_stale_lock
  sleep "$LOCK_POLL_SECS"
done

# Always release the lock on exit, regardless of success/failure.
cleanup() { rm -f "$LOCK_PID"; rmdir "$LOCK_DIR" 2>/dev/null || true; }
trap cleanup EXIT

# ---------------------------------------------------------------------------
# Run, appending a framed, timestamped block to the daily log.
# ---------------------------------------------------------------------------
START_TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
{
  echo "============================================================"
  echo "[$START_TS] BEGIN ${CMD}  (host=$(hostname -s) pid=$$)"
  echo "  project: $PROJECT_DIR"
  echo "  python : $PYTHON"
} >> "$LOG_FILE"

rc=0
# Forward-config flags (diagnosed 2026-06-17; see research/FORWARD_RUN.md). The
# free host's unfiltered /markets?status=open feed is 100% MVE parlay legs (probe:
# 8,000 markets, 0 non-MVE), so --source events is REQUIRED for `place` to reach
# the non-MVE classic-FLB universe; --rule-spec research/forward_rule.json corrects
# the category set (the frozen DEFAULT lists 'weather'/'climate' separately but
# Kalshi uses the single 'Climate and Weather'); --max-pages 1 caps each sweep.
# These are GLOBAL args (parsed before the subcommand) so they precede "$CMD".
# `reconcile` ignores source/max-pages (it fetches journalled tickers by ticker),
# but the rule keeps the scorecard's recorded rule consistent across commands.
# `appendix` takes --output-root after its subcommand (research/v0_appendix.py).
# The v2 commands read their sweep and rule from research/forward_v2_rule.json.
case "$CMD" in
  place)     HARNESS=(research.paper_trader --output-root data --rule-spec research/forward_rule.json
                      --source events --max-pages 1 place) ;;
  reconcile) HARNESS=(research.paper_trader --output-root data --rule-spec research/forward_rule.json
                      reconcile) ;;
  appendix)  HARNESS=(research.v0_appendix reconcile --output-root data) ;;
  v2-place)     HARNESS=(research.forward_v2 --output-root data place) ;;
  v2-reconcile) HARNESS=(research.forward_v2 --output-root data reconcile) ;;
esac

# Capture both streams into the log; preserve the harness exit code.
if "$PYTHON" -m "${HARNESS[@]}" >> "$LOG_FILE" 2>&1; then
  rc=0
else
  rc=$?
fi

END_TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "[$END_TS] END ${CMD}  exit=${rc}" >> "$LOG_FILE"

exit "$rc"
