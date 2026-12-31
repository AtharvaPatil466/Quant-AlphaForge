#!/bin/bash
#
# run_paper_trader.sh — robust wrapper that runs substrate #10's Phase 2 paper
# trader (research.paper_trader) FORWARD over wall-clock for launchd.
#
# Usage:  run_paper_trader.sh place
#         run_paper_trader.sh reconcile
#
# It is a READ-ONLY paper sim: no money, no auth, no orders. It journals intended
# entries (place) and settles resolved entries + rebuilds the scorecard (reconcile)
# under data/paper/. The underlying harness is resume-safe and idempotent.
#
# Behaviour:
#   - cd to the sub-project root, resolved from this script's own location
#     (NOT a hardcoded cwd) so launchd's WorkingDirectory cannot misroute it.
#   - uses the FULL python3.13 path (Homebrew 3.14 has broken pyexpat).
#   - appends timestamped stdout/stderr to data/paper/logs/<cmd>-YYYYMMDD.log.
#   - takes ONE atomic mkdir(2) lock shared by place AND reconcile, so the two
#     never overlap. They used to take separate locks: on 2026-08-13 a place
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
  place|reconcile) ;;
  *)
    echo "usage: $(basename "$0") {place|reconcile}" >&2
    exit 2
    ;;
esac

cd "$PROJECT_DIR"

LOG_DIR="$PROJECT_DIR/data/paper/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/${CMD}-$(date +%Y%m%d).log"

# ---------------------------------------------------------------------------
# One atomic lock for BOTH commands (mkdir is atomic on POSIX; no flock
# dependency). Wait for a held lock; clear it if older than 1h (crashed run).
# ---------------------------------------------------------------------------
LOCK_DIR="$PROJECT_DIR/data/paper/.paper_trader.lock"
LOCK_WAIT_SECS="${PAPER_TRADER_LOCK_WAIT_SECS:-1800}"
LOCK_POLL_SECS="${PAPER_TRADER_LOCK_POLL_SECS:-5}"
LOCK_STALE_SECS=3600

clear_stale_lock() {
  local lock_mtime age
  [ -d "$LOCK_DIR" ] || return 0
  # mtime epoch seconds: GNU/Linux `stat -c %Y` FIRST, then BSD/macOS `stat -f %m`.
  # Never BSD-first: GNU `stat -f` is --file-system, prints a report starting
  # "File:" and that text, not an epoch, gets captured (crashes under set -u).
  # BSD `stat -c` is an illegal option and prints nothing to stdout.
  lock_mtime=$(stat -c %Y "$LOCK_DIR" 2>/dev/null || stat -f %m "$LOCK_DIR" 2>/dev/null) || return 0
  age=$(( $(date +%s) - lock_mtime ))
  if [ "$age" -gt "$LOCK_STALE_SECS" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) WARN clearing stale lock (age ${age}s)" >> "$LOG_FILE"
    rmdir "$LOCK_DIR" 2>/dev/null || true
  fi
}

mkdir -p "$(dirname "$LOCK_DIR")"
deadline=$(( $(date +%s) + LOCK_WAIT_SECS ))
waited=0
until mkdir "$LOCK_DIR" 2>/dev/null; do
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
cleanup() { rmdir "$LOCK_DIR" 2>/dev/null || true; }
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
if [ "$CMD" = "place" ]; then
  EXTRA_FLAGS=(--rule-spec research/forward_rule.json --source events --max-pages 1)
else
  EXTRA_FLAGS=(--rule-spec research/forward_rule.json)
fi

# Capture both streams into the log; preserve the harness exit code.
if "$PYTHON" -m research.paper_trader --output-root data "${EXTRA_FLAGS[@]}" "$CMD" >> "$LOG_FILE" 2>&1; then
  rc=0
else
  rc=$?
fi

END_TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "[$END_TS] END ${CMD}  exit=${rc}" >> "$LOG_FILE"

exit "$rc"
