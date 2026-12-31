# Phase 2 paper-trader VPS deployment

> **Status as of 2026-12-31 — superseded; do not re-host v0.** The v0 forward
> harness ran 2026-06-17 → 2026-07-27 and its record is frozen at 694 entries,
> 123 settlements and 571 open positions (consistent with FLB, not established).
> The v0 CLI is retired, and the open positions are to be reconciled into a
> separate settlements-only appendix with no new entries. The registered v1
> cohort is infeasible as registered. This runbook is kept as history.
> [v0 correction](../research/FORWARD_V0_CORRECTION_2026-12-03.md) ·
> [v1 feasibility](../research/V1_FEASIBILITY_2026-12-04.md)

Why: the forward paper run is the substrate's primary path (design §11 — Phase 1
was underpowered on the free host, so the evidence has to accumulate forward over
wall-clock). The laptop decommission on 2026-07-27 `bootout`'d all three launchd
agents; the scorecard has been frozen since the last manual reconcile on
**2026-08-13** at **123 / 200 resolved**. It only advances again with a 24/7 host.

Unlike the microstructure collector this is a **periodic batch job**, not a
daemon: `place` 3x/day, `reconcile` 1x/day, `digest` weekly. So there is no
`restart: always` service — host cron drives `docker compose run --rm`.

## Critical pre-check: carry the journal across

`alphaforge-prediction/.gitignore` ignores `data/` wholesale, so **a git clone
brings none of the accumulated record.** `data/paper/journal.jsonl` (**694
entries** over 694 unique tickers, **123 settlements**) *is* the substrate's
evidence — it cannot be regenerated, because the free Kalshi host does not serve
deep settled history (design §16 ADDENDUM).

Copy it explicitly, and verify the count on the far side before starting cron:

    rsync -a alphaforge-prediction/data/paper/ vps:~/alphaforge/alphaforge-prediction/data/paper/

    # on the VPS — must print Counter({'entry': 694, 'settle': 123}) before you install cron
    python3 -c "import json,collections;print(collections.Counter(json.loads(l)['kind'] for l in open('data/paper/journal.jsonl')))"

If that count is wrong, stop. Starting `place` against an empty journal begins a
new accumulation from zero and silently abandons 61.5% of the target.

**Why `paper_scorecard.md` says "Entries placed 687" (and 564 open):** the
scorecard is a stale snapshot, not a second count. `reconcile` loads the journal
once at start and builds the scorecard from that in-memory copy. On 2026-08-13
the last reconcile ran from before 20:55:21Z to 20:57:31Z (its 57 settlements
are stamped 20:55:30Z–20:57:31Z). A `place` run overlapped it and appended the
last 7 entries at 20:55:21Z, after reconcile had loaded the journal. `place` and
`reconcile` took separate locks then, so nothing stopped the overlap. Nothing
has rebuilt the scorecard since, so it still shows 687 = 694 − 7, and
564 = 687 − 123. Check against the journal count above, never the scorecard.
The first VPS reconcile (step 5) rewrites it to 694 placed / 571 open.
`run_paper_trader.sh` now takes one lock shared by both commands and waits for
it (up to 30 min) instead of skipping, so a manual run during a scheduled one
queues behind it rather than overlapping.

## Steps

1. Provision Ubuntu VPS (Hetzner CX22 class is ample — this is 4 API sweeps/day),
   install Docker + compose plugin.

2. Copy both sub-projects — the image build needs the sibling gauntlet package:

       rsync -a --exclude data --exclude .venv --exclude __pycache__ \
           alphaforge-prediction/ vps:~/alphaforge/alphaforge-prediction/
       rsync -a --exclude .venv --exclude __pycache__ \
           alphaforge-gauntlet/ vps:~/alphaforge/alphaforge-gauntlet/

3. Carry the journal across and verify it (see pre-check above).

4. Set the host timezone to match the original cadence, or the 09/15/21 sweeps
   drift relative to the run they are continuing:

       sudo timedatectl set-timezone Asia/Kolkata

5. Build and smoke-test one reconcile. This is read-only (no auth, no orders) and
   idempotent, so it is safe to run ad hoc:

       cd ~/alphaforge/alphaforge-prediction/deploy
       docker compose build
       docker compose run --rm papertrader reconcile

   Expect ~7 new settlements — of the 571 open entries only that many have a
   `close_time` in the past; the rest are long-dated (139 close 2029-01, 78 in
   2045-01). **This is why `place` must run too:** reconcile alone takes the
   count to ~130 and then flatlines. The remaining ~70 resolutions have to come
   from newly placed short-dated contracts.

6. Configure the journal backup, prove it once by hand, then install cron (edit
   `DEPLOY_DIR` in the file first). Root, because the jobs need docker and log
   to `/var/log`; if the microstructure collector shares this host, read the
   crontab header first — `crontab FILE` replaces the whole table:

       sudo apt install rclone && rclone config      # if BACKUP_DEST is a remote
       cp deploy/ops.env.example deploy/ops.env      # set BACKUP_DEST + alert channel
       sudo deploy/backup_journal.sh                 # must end "ok ... lines=817"
       python3 deploy/deadman.py --dry-run           # see Alerts
       sudo crontab deploy/crontab
       sudo crontab -l     # verify

7. Confirm the next scheduled `place` actually fired:

       tail -40 ~/alphaforge/alphaforge-prediction/data/paper/logs/place-$(date +%Y%m%d).log

## Journal backup

`deploy/backup_journal.sh`, nightly at 23:50 (after the 21:00 place and the
23:30 reconcile):

    50 23 * * *  $DEPLOY_DIR/backup_journal.sh >> /var/log/alphaforge-journal-backup.log 2>&1

It snapshots complete lines only (safe mid-append), uploads
`journal-YYYY-MM-DD.jsonl` (UTC date) to `BACKUP_DEST` with rclone, then reads
it back and requires an identical sha256 and line count, else it exits 1. One
dated copy per day, never pruned (~0.4 MB each). Restore = copy the newest
dated file back to `data/paper/journal.jsonl` and re-run the count check above.

## Alerts

`deploy/deadman.py` (stdlib only, host `python3`), every 30 min from
`deploy/crontab`:

    */30 * * * *  python3 $DEPLOY_DIR/deadman.py >> /var/log/alphaforge-papertrader-deadman.log 2>&1

| Key | Fires when | Default |
|---|---|---|
| `place` | no `END place exit=0` line in `data/paper/logs/place-*.log` for `DEADMAN_PLACE_HOURS` | 25 h (12 h schedule gap + two failed runs) |
| `reconcile` | same for `reconcile-*.log`, `DEADMAN_RECONCILE_HOURS` | 49 h |
| `journal` | `journal.jsonl` unwritten for `DEADMAN_JOURNAL_HOURS` | 168 h |

Why not journal writes alone: `place` appends only when a sweep finds a
contract it hasn't traded, and `reconcile` only when one settles. From
2026-06-17 to 2026-07-27 the laptop ran place 3x/day (38 days of logs) but the
journal was written on 7 days, with a 14-day gap while every job was healthy. A
journal-only check short enough to cover the 12 h between runs would page
almost daily. The run logs show whether the jobs work. `journal` is a slower
signal that accumulation has stalled.

Configure in `deploy/ops.env` (copy `ops.env.example`): `ALERT_CHANNEL=telegram`
+ `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`, or `ALERT_CHANNEL=smtp` +
`SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_TO`. One
message when the problem set changes, a reminder every `ALERT_REPEAT_HOURS`
(24) while it persists, one RECOVERED when it clears (state in
`deploy/.deadman_state.json`). A failed send exits 2 and is retried next run.

    python3 deploy/deadman.py --dry-run     # print what would be sent; state untouched
    python3 deploy/deadman.py --self-test   # asserts staleness + de-dup logic

Right after cutover the carried-over laptop logs and journal are months old, so
expect one ALERT. It clears once the step-5 reconcile and the first scheduled
`place` succeed. An on-host script cannot report its own host's death: set
`HEALTHCHECKS_URL` (pinged every run) for an external dead-man.

## v0 settlements-only appendix

The v0 record is frozen (`research/frozen_v0/`, see
`research/FORWARD_V0_CORRECTION_2026-12-03.md`). Its 571 open entries settle
into a separate appendix, never into the frozen copy or the v0/v1 journals:

    python -m research.v0_appendix reconcile --dry-run    # fetch + count, writes nothing
    python -m research.v0_appendix reconcile              # appends to data/v0_appendix/settlements.jsonl
    python -m research.v0_appendix reconcile --output-root PATH

Run from `alphaforge-prediction/`, or in the container with
`docker compose run --rm --entrypoint python papertrader -m research.v0_appendix reconcile`.
It checks the frozen journal against its recorded SHA-256 and the frozen files' bytes before and after, writes
settlement records only (v0 accounting, `paper_trader.settle_entry`), skips
tickers already in the appendix, refuses any ticker outside the open v0 set,
and raises on a nonbinary settlement value. It takes `data/v0_appendix/.lock`
while it reads and appends. It stops and exits 1 when the client's retries
are exhausted by a 429, a 5xx or a timeout (`"stopped"` in the output);
rerunning resumes where it stopped.

Scheduling: not scheduled. `deploy/crontab` still drives
`research.paper_trader place|reconcile` through `scripts/run_paper_trader.sh`;
that v0 CLI is retired and exits 2 for both, so those entries fail as written,
and `research.forward_v1` has no cron entry. On 2026-12-31, 16 of the 571 open
v0 entries had a `close_time` in the past and 528 close in 2029 or later, so
the appendix needs at most a weekly or monthly run. Scheduling it would need
its own cron line (the wrapper accepts only `place|reconcile`) and its own
dead-man key.

## Back out

`crontab -r` stops accumulation; the journal is append-only and fsync'd, so a
mid-run kill loses at most the in-flight sweep. To return to the laptop, the
launchd plists are preserved in `ops/launchagents-disabled/`.

## What this does NOT do

It does not re-open the Phase 1 rule question. The forward run continues under
`research/forward_rule.json` (`provisional-FLB-v0`), which is a PROVISIONAL rule,
not a Phase 1 survivor cell. Changing the rule — including narrowing the fade
band away from the 1c-median junk it is currently filling with — resets the
resolved count, so it is a decision to make *before* re-hosting, not after.
