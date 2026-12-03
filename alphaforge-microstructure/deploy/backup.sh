#!/bin/sh
# Nightly off-VPS backup of the collector's data/ — live-only capture, so it
# is unrecoverable if the VPS disk dies. Cron: 02:30 daily (deploy/crontab).
#
# BACKUP_DEST (deploy/ops.env) is any rclone destination: b2:bucket/path,
# s3:bucket/path, an sftp remote pointing back at the laptop, or a local path.
# `rclone copy` is additive (a local deletion never propagates) and verifies
# each transfer's checksum where the backend supports it.
set -eu

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
[ -f "$DEPLOY_DIR/ops.env" ] && . "$DEPLOY_DIR/ops.env"
: "${BACKUP_DEST:?set BACKUP_DEST in $DEPLOY_DIR/ops.env (see ops.env.example)}"

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup $DEPLOY_DIR/../data -> $BACKUP_DEST/data"
# --min-age 10m skips files still being written (the old layout rewrites the
# open hour file every flush) and fresh temp files; they go out next night.
rclone copy "$DEPLOY_DIR/../data" "$BACKUP_DEST/data" \
    --min-age 10m --exclude '.*' --exclude '*.tmp' --transfers 4
echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] backup complete"
