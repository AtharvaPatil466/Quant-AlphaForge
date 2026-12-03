#!/bin/sh
# Host-side autoheal: restart the collector when Docker marks it unhealthy.
#
# `restart: always` only reacts to the process exiting; an alive-but-wedged
# collector stays "unhealthy" forever without this. Chosen over the
# willfarrell/autoheal sidecar because that needs /var/run/docker.sock mounted
# into a third-party image (root on the host) and is one more image to pin;
# host cron already runs backup + alerts. Cron: every minute (deploy/crontab).
set -u

C="${COLLECTOR_CONTAINER:-alphaforge-collector}"

# Container absent/stopped -> nothing to heal; deadman.py reports the staleness.
status="$(docker inspect -f '{{.State.Health.Status}}' "$C" 2>/dev/null)" || exit 0
[ "$status" = "unhealthy" ] || exit 0

# Probe output (why it failed): docker inspect -f '{{json .State.Health.Log}}' alphaforge-collector
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $C unhealthy -> docker restart"
# 60 s grace so the collector's SIGTERM handler can flush its 30 s buffer.
docker restart -t 60 "$C"
