#!/bin/sh
# Nightly off-VPS backup of data/v0_appendix/settlements.jsonl, the appendix
# record. The free Kalshi host does not serve deep settled history, so it may
# not be re-fetchable later (see DEPLOY.md). The frozen v0 journal is in git
# (research/frozen_v0/) and needs no backup. Writes one dated copy per UTC day
# (v0-appendix-YYYY-MM-DD.jsonl; never pruned, small) and verifies it by reading
# it back from the destination: sha256 and line count must match. Until the
# first settlement the file does not exist and the backup exits 1.
#
# BACKUP_DEST (deploy/ops.env) is any rclone destination: b2:bucket/path,
# s3:bucket/path, an sftp remote, or a local path. Cron: deploy/crontab.
# Exits nonzero on any failure.
set -eu

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
[ -f "$DEPLOY_DIR/ops.env" ] && . "$DEPLOY_DIR/ops.env"
: "${BACKUP_DEST:?set BACKUP_DEST in $DEPLOY_DIR/ops.env (see ops.env.example)}"
JOURNAL="${JOURNAL:-$DEPLOY_DIR/../data/v0_appendix/settlements.jsonl}"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

[ -s "$JOURNAL" ] || { echo "journal missing or empty, refusing: $JOURNAL" >&2; exit 1; }
# Complete lines only: the appendix run may be appending right now.
lines="$(wc -l < "$JOURNAL" | tr -d ' ')"
head -n "$lines" "$JOURNAL" > "$TMP/journal.jsonl"

dest="$BACKUP_DEST/v0-appendix-$(date -u +%Y-%m-%d).jsonl"
rclone copyto "$TMP/journal.jsonl" "$dest"
rclone cat "$dest" > "$TMP/readback.jsonl"

want="$(sha256sum < "$TMP/journal.jsonl" | cut -d' ' -f1)"
got="$(sha256sum < "$TMP/readback.jsonl" | cut -d' ' -f1)"
got_lines="$(wc -l < "$TMP/readback.jsonl" | tr -d ' ')"
if [ "$want" != "$got" ] || [ "$got_lines" != "$lines" ]; then
    echo "VERIFY FAILED: $dest has $got_lines lines sha256 $got; expected $lines lines sha256 $want" >&2
    exit 1
fi
echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] ok $dest lines=$lines sha256=$want"
