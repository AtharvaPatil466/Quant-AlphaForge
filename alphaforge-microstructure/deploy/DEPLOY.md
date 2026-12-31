# Collector VPS deployment

> **Status as of 2026-12-31.** The alpha study closed NOT RUN on 2026-12-04;
> no Phase 0 window was certified and no Phase 1 is scheduled. The collector
> remains as engineering infrastructure, and this guide is kept for running it.
> References below to Phase 0 accumulation and Phase 1 describe the closed plan.
> [Closure](../research/CLOSURE_2026-12-04.md)

Why: the laptop is not a viable 24/7 collection host — machine sleep produced
multi-hour book gaps nightly throughout the Phase 0 window (~14% of hour-buckets
missing as of 2026-07-19, vs a <0.1% gap budget). A $10-20/mo VPS running the
container below is the durable fix.

## Region: Tokyo or Singapore

Binance blocks US-based IPs from the futures endpoints (`fapi.binance.com`), so
**never a US region**. Pick Tokyo or Singapore (closest to Binance's matching
engine, and the latency the Phase 0 data assumes): e.g. AWS `ap-northeast-1` /
`ap-southeast-1`, Vultr / Linode Tokyo or Singapore, Hetzner Singapore.

The trade tape is REST-polled because the laptop's IP is region-gated for the
`btcusdt@aggTrade` WebSocket stream (see ../COLLECTOR_NOTES.md). A VPS IP may
be gated differently — in either direction — so run the probe there before
committing (step 3):

- If WS `aggTrade` delivers frames on the VPS, the native stream is preferred
  over REST polling (fidelity upgrade) — but switching trade source mid-window
  is a data-provenance change; document it in COLLECTOR_NOTES.md first.
- If `fapi.binance.com` REST itself is blocked from the region, pick another.

## Disk sizing

Measured on the laptop data (`alphaforge-microstructure/data/`, 3.8 GB on
2026-12-03), from parquet footers, over the hours with no hole > 60 s:

| Stream | Rate when collecting 24/7 |
|---|---|
| Book (L2 top-20, 9.8 rows/s ≈ the 100 ms cadence, ~176 B/row) | ~125 MB/day median, 152 p90, 173 max |
| Trades (aggTrades) | ~12 MB/day median hour; 20 MB/day averaged over 107 covered days; 42 max |

**≈150 MB/day → ~13–16 GB per 90 days** (~19 GB if every hour ran at the
observed max). Earlier "30–45 GB per 90 days" estimates are 2–3× high. A
40 GB disk (Hetzner CX22 class) holds ~90 days plus OS + Docker (~5 GB) with
headroom; past ~150 days, grow the disk or prune what the backup already holds.
The per-flush file layout adds one parquet footer per flush; re-measure after
the first week with `du -sh data/*`.

## Health model: liveness restarts, quality alerts

| What | Checks | Action |
|---|---|---|
| `deploy/liveness.py` (container HEALTHCHECK, every 1 min) | newest `*.parquet` for book AND trades ≤ 5 min old; PID 1 is the collector | unhealthy after ~8 min of silence → `deploy/autoheal.sh` (host cron, every minute) runs `docker restart` |
| `collector.health_check` (strict: 24h hour-bucket gaps, gap-event churn) | data quality vs the Phase 0 gap budget | alert only, via `deploy/deadman.py` |

Why split: a fresh host fails the strict check for its first ~22h (it has no
24h of buckets yet), and a gap that already happened can't be fixed by a
restart — so it must never drive restarts. `restart: always` covers process
exit; it does NOT restart unhealthy containers, hence `autoheal.sh` — a host
cron script rather than the `willfarrell/autoheal` sidecar, because the sidecar
needs the Docker socket (root on the host) mounted into a third-party image.

Liveness checks are layout-agnostic: they glob `*.parquet` recursively under
the two newest day dirs and ignore hidden (`.x`) and `*.tmp` files, so they
work for both `<day>/<HH>.parquet` and `<day>/<HH>/part-<ns>.parquet`.

## Steps

1. Provision Ubuntu VPS (Tokyo/Singapore, ≥ 40 GB disk), install Docker +
   compose plugin and `rclone` (`apt install rclone`).
2. Copy the sub-project (excluding accumulated data):

       rsync -a --exclude data --exclude logs --exclude .venv \
           alphaforge-microstructure/ vps:/srv/alphaforge/alphaforge-microstructure/

3. Build, then run the region probe from the image (the host has no aiohttp):

       cd /srv/alphaforge/alphaforge-microstructure
       docker compose -f deploy/docker-compose.yml build
       docker compose -f deploy/docker-compose.yml run --rm collector python -m validation.feed_probe

   Decide trade source (see Region).
4. Start:

       docker compose -f deploy/docker-compose.yml up -d
       docker compose -f deploy/docker-compose.yml ps   # "healthy" within ~2 min

5. Backup + autoheal + alerts: `cp deploy/ops.env.example deploy/ops.env`,
   set `BACKUP_DEST` (`rclone config` first for a remote) and the alert channel
   (see Alerts), test with `sudo deploy/backup.sh` and
   `python3 deploy/deadman.py --dry-run`, then edit `MICRO_DEPLOY` in `deploy/crontab` and
   `sudo crontab deploy/crontab` (read its header if the Kalshi trader shares
   the host — `crontab FILE` replaces the whole table).
6. Only after the VPS collector shows OK health for 24h: stop the laptop agent

       launchctl bootout gui/$(id -u)/com.alphaforge.microstructure

   and record the cutover timestamp in COLLECTOR_NOTES.md — the gap detector
   needs it to attribute the handover seam.

## Backup

`deploy/backup.sh` — nightly at 02:30 from `deploy/crontab`:

    30 2 * * *  $MICRO_DEPLOY/backup.sh >> /var/log/alphaforge-backup.log 2>&1

`rclone copy data/ $BACKUP_DEST/data`, additive (local deletions never
propagate), checksum-verified per transfer, skipping files modified in the last
10 min (the file being written goes out the next night). Destination is any
rclone remote in `deploy/ops.env`; to keep the old flow, point an rclone sftp
remote at the laptop, where `ops/backup_critical_data.sh` picks it up.

Compaction runs at 02:00, before the backup (`collector.compact`: each finished
hour becomes one `<HH>/compact-<N>.parquet`, stale `.tmp` files are removed).
Because the backup is additive, the remote keeps the part files that compaction
deleted locally, next to the compact file that covers them. That is harmless:
`hour_parquet_files` skips every part a compact file covers, so a restored copy
still reads each row exactly once.

## Alerts

`deploy/deadman.py` (stdlib only, host `python3`), every 15 min from
`deploy/crontab`:

    */15 * * * * python3 $MICRO_DEPLOY/deadman.py >> /var/log/alphaforge-collector-deadman.log 2>&1

| Key | Fires when | Default |
|---|---|---|
| `book_snapshots` / `trades` | no new parquet in that stream for `DEADMAN_HOURS` (autoheal restarts aren't fixing it) | 1 h |
| `quality` | `QUALITY_CMD` (strict `collector.health_check` via `docker exec`) exits ≥ `QUALITY_ALERT_RC` | rc ≥ 2 (CRITICAL) |

Configure in `deploy/ops.env` (copy `ops.env.example`): `ALERT_CHANNEL=telegram`
+ `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`, or `ALERT_CHANNEL=smtp` +
`SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_TO`. One
message when the problem set changes, a reminder every `ALERT_REPEAT_HOURS`
(24) while it persists, one RECOVERED when it clears (state in
`deploy/.deadman_state.json`). A failed send exits 2 and is retried next run.

    python3 deploy/deadman.py --dry-run     # print what would be sent; state untouched
    python3 deploy/deadman.py --self-test   # asserts staleness + de-dup logic

Expect one `quality` alert on a fresh host (no 24h of buckets yet); it
recovers after ~22h. An on-host script cannot report its own host's death:
set `HEALTHCHECKS_URL` (pinged every run) and healthchecks.io alerts when the
pings stop — reuse the laptop watchdog's check so the dead-man follows the
collector.

## Restart-clock decision (user call, not ops)

Whether the accumulation clock restarts at cutover is a Phase 0 governance
question — a host change mid-window mixes two collection environments. The
conservative read of the design contract is: restart the 30-day clock on the
VPS. Decide explicitly and file it in research/ before Phase 1 consumes the
data.
