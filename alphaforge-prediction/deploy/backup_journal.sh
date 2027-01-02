#!/bin/sh
# Nightly off-VPS backup of the Kalshi records that may not be re-fetchable
# later, because the free Kalshi host does not serve deep settled history (see
# DEPLOY.md):
#   data/v0_appendix/settlements.jsonl  -> v0-appendix-YYYY-MM-DD.jsonl
#   data/forward_v2/journal.jsonl       -> forward-v2-YYYY-MM-DD.jsonl
# The frozen v0 journal is in git (research/frozen_v0/) and needs no backup.
# The v2 scorecard is rebuilt from its journal and is not copied. Writes one
# dated copy per file per UTC day (never pruned, small) and verifies each by
# reading it back from the destination: sha256 and line count must match. Each
# file is backed up even if the other fails. Until the first appendix
# settlement the appendix file does not exist and the backup exits 1. Until
# forward v2 journals its first entry its journal does not exist and is skipped.
#
# BACKUP_DEST (deploy/ops.env) is any rclone destination: b2:bucket/path,
# s3:bucket/path, an sftp remote, or a local path. Cron: deploy/crontab.
# Exits nonzero on any failure.
set -eu

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
[ -f "$DEPLOY_DIR/ops.env" ] && . "$DEPLOY_DIR/ops.env"
: "${BACKUP_DEST:?set BACKUP_DEST in $DEPLOY_DIR/ops.env (see ops.env.example)}"
JOURNAL="${JOURNAL:-$DEPLOY_DIR/../data/v0_appendix/settlements.jsonl}"
V2_JOURNAL="${V2_JOURNAL:-$DEPLOY_DIR/../data/forward_v2/journal.jsonl}"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# backup FILE NAME: copy FILE's complete lines to $BACKUP_DEST/NAME-<UTC date>.jsonl
# and verify the copy. Every step returns on failure by hand: set -e does not
# apply inside a function that is called from an || list.
backup() {
    [ -s "$1" ] || { echo "journal missing or empty, refusing: $1" >&2; return 1; }
    # Complete lines only: a run may be appending right now.
    lines="$(wc -l < "$1" | tr -d ' ')"
    head -n "$lines" "$1" > "$TMP/$2.jsonl" || return 1
    dest="$BACKUP_DEST/$2-$(date -u +%Y-%m-%d).jsonl"
    rclone copyto "$TMP/$2.jsonl" "$dest" || return 1
    rclone cat "$dest" > "$TMP/$2.readback" || return 1
    want="$(sha256sum < "$TMP/$2.jsonl" | cut -d' ' -f1)"
    got="$(sha256sum < "$TMP/$2.readback" | cut -d' ' -f1)"
    got_lines="$(wc -l < "$TMP/$2.readback" | tr -d ' ')"
    if [ -z "$want" ] || [ "$want" != "$got" ] || [ "$got_lines" != "$lines" ]; then
        echo "VERIFY FAILED: $dest has $got_lines lines sha256 $got; expected $lines lines sha256 $want" >&2
        return 1
    fi
    echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] ok $dest lines=$lines sha256=$want"
}

rc=0
backup "$JOURNAL" v0-appendix || rc=1
if [ -e "$V2_JOURNAL" ]; then
    backup "$V2_JOURNAL" forward-v2 || rc=1
else
    echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] skip: no forward v2 journal yet ($V2_JOURNAL)"
fi
exit "$rc"
