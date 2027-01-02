# Phase 2 paper-trader VPS deployment

> **Status as of 2026-12-31 — superseded; do not re-host v0.** The v0 forward
> harness ran 2026-06-17 → 2026-07-27 and its record is frozen at 694 entries,
> 123 settlements and 571 open positions (consistent with FLB, not established).
> The v0 CLI is retired, and the open positions are to be reconciled into a
> separate settlements-only appendix with no new entries. The registered v1
> cohort is infeasible as registered. This runbook is kept as history.
> [v0 correction](../research/FORWARD_V0_CORRECTION_2026-12-03.md) ·
> [v1 feasibility](../research/V1_FEASIBILITY_2026-12-04.md)

## What this deploy does now

It schedules one research job (plus the backup and dead-man below): the v0
settlements-only appendix, daily at 23:30 from `deploy/crontab`, as
`scripts/run_paper_trader.sh appendix` in the container. That runs `python -m research.v0_appendix reconcile --output-root data`,
which settles resolved open v0 entries into
`data/v0_appendix/settlements.jsonl` (see the appendix section below). It
places nothing and never writes `research/frozen_v0/` or the v0/v1 journals.
Most daily runs add nothing, because most open entries close in 2029 or later.

Not scheduled: the v0 `place` and `reconcile` commands (retired; that CLI exits
2), the v0 weekly digest (retired), `research.forward_v1`, and the forward v2
commands. Whether to run v1 or register a new cohort is the owner's pending
Stage 3 decision ([memo](../../docs/STAGE3_DECISION_MEMO_2026-12-31.md)); until
then nothing on this host places entries. Forward v2 has wrapper commands
(`v2-place`, `v2-reconcile`) but no cron lines, and `v2-place` exits 2 until v2
is registered; see [Forward v2 (after registration)](#forward-v2-after-registration).

**The host must reach `api.elections.kalshi.com`.** From the owner's current
network the provider's DNS returns the provider's own address for that name
and connections time out, so the appendix cannot run from there. The VPS has
to sit somewhere Kalshi is reachable and where collecting from it is permitted
(Kalshi's terms and local rules; the owner's call). Check from the VPS before
installing cron:

    curl -sS -o /dev/null -w '%{http_code}\n' 'https://api.elections.kalshi.com/trade-api/v2/markets?limit=1'   # expect 200

## Steps

1. Provision a small Ubuntu VPS where the check above returns 200, and install
   Docker + the compose plugin.

2. Copy both sub-projects. The image build needs the sibling gauntlet package:

       rsync -a --exclude data --exclude .venv --exclude __pycache__ \
           alphaforge-prediction/ vps:~/alphaforge/alphaforge-prediction/
       rsync -a --exclude .venv --exclude __pycache__ \
           alphaforge-gauntlet/ vps:~/alphaforge/alphaforge-gauntlet/

   No journal needs carrying: the frozen v0 record is in git
   (`research/frozen_v0/`) and is baked into the image. If another host
   already has a `data/v0_appendix/settlements.jsonl`, copy it to the same
   path first; the run skips tickers already in it.

3. Build, then dry-run (fetches every open entry, writes nothing):

       cd ~/alphaforge/alphaforge-prediction/deploy
       docker compose build
       docker compose run --rm --entrypoint python papertrader -m research.v0_appendix reconcile --dry-run

   Expect `"stopped": null` and `"unchecked": 0`. `"stopped": "unreachable"`,
   `"rate_limited"` or `"all_failed"` (every ticker returned an error, for
   example a 403 geo-block) means the host cannot use the API; stop there.

4. One real run through the wrapper, which writes the first log the dead-man reads:

       docker compose run --rm papertrader appendix; echo "exit=$?"
       tail -30 "$(ls -t ../data/paper/logs/appendix-*.log | head -1)"   # ends "END appendix  exit=0"

5. Configure backup and alerts, then install cron (edit `DEPLOY_DIR` in the
   file first). Root, because the jobs need docker and log to `/var/log`; if
   the microstructure collector shares this host, read the crontab header
   first, because `crontab FILE` replaces the whole table:

       sudo apt install rclone && rclone config      # if BACKUP_DEST is a remote
       cp deploy/ops.env.example deploy/ops.env      # set BACKUP_DEST + alert channel
       sudo deploy/backup_journal.sh                 # exits 1 until the first settlement exists
       python3 deploy/deadman.py --dry-run           # see Alerts
       sudo crontab deploy/crontab
       sudo crontab -l     # verify

6. The next day, confirm the scheduled run fired and succeeded:

       tail -30 "$(ls -t ~/alphaforge/alphaforge-prediction/data/paper/logs/appendix-*.log | head -1)"

## Appendix backup

`deploy/backup_journal.sh`, nightly at 23:50 (after the 23:30 appendix run):

    50 23 * * *  $DEPLOY_DIR/backup_journal.sh >> /var/log/alphaforge-journal-backup.log 2>&1

It snapshots complete lines of `data/v0_appendix/settlements.jsonl` (safe
mid-append), uploads `v0-appendix-YYYY-MM-DD.jsonl` (UTC date) to
`BACKUP_DEST` with rclone, then reads it back and requires an identical sha256
and line count, else it exits 1. One dated copy per day, never pruned. Until
the first settlement is written the file does not exist and the backup exits 1
("journal missing or empty"). Restore = copy the newest dated file back to
`data/v0_appendix/settlements.jsonl`. The frozen v0 journal is in git and is
not backed up here.

It does the same for the forward v2 journal, `data/forward_v2/journal.jsonl`,
as `forward-v2-YYYY-MM-DD.jsonl`, once that file exists; before then it logs
`skip: no forward v2 journal yet`. The v2 scorecard is rebuilt from the
journal and is not copied. A failure on one file does not stop the other, and
either failure makes the run exit 1. Restore = copy the newest dated file back
to `data/forward_v2/journal.jsonl`.

## Alerts

`deploy/deadman.py` (stdlib only, host `python3`), every 30 min from
`deploy/crontab`:

    */30 * * * *  python3 $DEPLOY_DIR/deadman.py >> /var/log/alphaforge-papertrader-deadman.log 2>&1

| Key | Fires when | Default |
|---|---|---|
| `appendix` | no `END appendix exit=0` line in `data/paper/logs/appendix-*.log` for `DEADMAN_APPENDIX_HOURS` | 49 h (daily run + one failed run) |
| `v2_place` | only with `DEADMAN_V2=1`: no `END v2-place exit=0` in `data/paper/logs/v2-place-*.log` for `DEADMAN_V2_PLACE_HOURS` | 17 h (3 runs a day + one failed run) |
| `v2_reconcile` | only with `DEADMAN_V2=1`: no `END v2-reconcile exit=0` in `data/paper/logs/v2-reconcile-*.log` for `DEADMAN_V2_RECONCILE_HOURS` | 49 h (daily run + one failed run) |

`DEADMAN_V2` is unset or 0 until forward v2's cron lines are installed, so the
v2 keys are not checked before then.

A run that stops because the API is rate-limited or unreachable exits 1 and
logs `END appendix exit=1`. A run that gives up waiting for the lock logs
`SKIP appendix` and no END line. Neither counts as a success, so a host that
loses the API alerts within 49 h. A run in which every ticker returns a 4xx
(`"stopped": "all_failed"`) also exits 1. A run with only some per-ticker
errors still exits 0, so check `"errors"` in the first logs. The settlements file itself is not
watched: it is written only when an entry settles, so long gaps are normal.

Configure in `deploy/ops.env` (copy `ops.env.example`): `ALERT_CHANNEL=telegram`
+ `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`, or `ALERT_CHANNEL=smtp` +
`SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_TO`. One
message when the problem set changes, a reminder every `ALERT_REPEAT_HOURS`
(24) while it persists, one RECOVERED when it clears (state in
`deploy/.deadman_state.json`). A failed send exits 2 and is retried next run.

    python3 deploy/deadman.py --dry-run     # print what would be sent; state untouched
    python3 deploy/deadman.py --self-test   # asserts staleness + de-dup logic

Before step 4 there is no appendix log, so the dead-man reports `appendix`.
An on-host script cannot report its own host's death: set `HEALTHCHECKS_URL`
(pinged every run) for an external dead-man.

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

Scheduling: `deploy/crontab` runs it daily at 23:30 as
`docker compose run --rm papertrader appendix`, the wrapper's `appendix`
command (same lock, log format and exit-code pass-through as the retired v0
commands; log in `data/paper/logs/appendix-YYYYMMDD.log`). Its dead-man key
is `appendix` (see Alerts). On 2026-12-31, 16 of the 571 open
v0 entries had a `close_time` in the past and 528 close in 2029 or later, so
the appendix needs at most a weekly or monthly run. A daily run is cheap
(one GET per still-open entry at the client's 4 req/s ceiling) and lets the
dead-man notice a lost API connection within two days.

## Back out

`crontab -r` stops the appendix run. The appendix is append-only and fsync'd
and a rerun resumes where it stopped, so a mid-run kill loses at most the
in-flight fetch. The launchd plists in `scripts/` are the retired v0 agents and
call the retired commands; do not load them.

## Forward v2 (after registration)

`research/forward_v2.py` is the harness for a new Kalshi cohort that sweeps
every page of open events with a per-series admission cap (Stage 3 memo,
Option A). **It is not registered.** Its parameters are in
`research/forward_v2_rule.json`, whose `status` is `DRAFT - not registered`.
While `PROTOCOL`, `PROTOCOL_HASH` or `RULE_HASH` in `forward_v2.py` is `None`,
while either file differs from its recorded SHA-256, or while the rule status
starts with `DRAFT`, `place` refuses with exit status 2. Nothing below is
installed until registration.

    python -m research.forward_v2 place --dry-run   # sweep + admission, prints counts, writes nothing
    python -m research.forward_v2 place             # journals into data/forward_v2/journal.jsonl
    python -m research.forward_v2 reconcile         # settles resolved entries, rewrites scorecard.json
    python -m research.forward_v2 scorecard         # rewrites data/forward_v2/scorecard.json

In the container: `docker compose run --rm papertrader v2-place` or
`v2-reconcile` (the wrapper's shared lock and log format; logs in
`data/paper/logs/v2-place-YYYYMMDD.log` and `v2-reconcile-YYYYMMDD.log`).
`place --dry-run` is allowed while unregistered:
`docker compose run --rm --entrypoint python papertrader -m research.forward_v2 place --dry-run`.
It reports admissions per arm and per series, the distinct-series count and
skips by reason (`event_used`, `arm_full`, `series_cap`).

A sweep that fails on any page admits nothing and exits 1 with `"stopped"`:
`rate_limited`, `unreachable` (5xx or timeouts after the client's retries),
`all_failed` (the first page returned a 4xx, for example a 403 geo-block) or
`incomplete` (a later page failed). `reconcile` handles failures as the
appendix does, including `all_failed` when every market fetch returns a 4xx.

### Cron lines to add once registered

Add these to `deploy/crontab` (same `DEPLOY_DIR`), then set `DEADMAN_V2=1` in
`deploy/ops.env`. Placement runs `sweeps_per_day` (3) times a day, 8 hours
apart. Reconcile runs at 23:00, before the 23:30 appendix run and the 23:50
backup; all three share the wrapper's lock, so an overrun makes the next job
wait rather than overlap.

    0 1,9,17 * * *   cd $DEPLOY_DIR && docker compose run --rm papertrader v2-place >> /var/log/alphaforge-v2-place.log 2>&1
    0 23 * * *       cd $DEPLOY_DIR && docker compose run --rm papertrader v2-reconcile >> /var/log/alphaforge-v2-reconcile.log 2>&1

`deploy/backup_journal.sh` already includes `data/forward_v2/journal.jsonl`
and `deploy/deadman.py` already has the `v2_place` / `v2_reconcile` keys; no
other deploy change is needed.

### Pre-start checklist

From the [Stage 3 memo](../../docs/STAGE3_DECISION_MEMO_2026-12-31.md),
"What any new registration must fix in advance" and "Operations". All must be
done before the start date.

- [ ] **Trial count.** Every variant is counted (sizing, cost, filter) and the floor is looked up in the memo's grid.
- [ ] **Start date.** The forward start date is named in the registration.
- [ ] **Target N and stopping rule.** `target_per_arm` is fixed, with one analysis at completion and stated handling of void or unresolved events. No early looks.
- [ ] **Sweep definition.** Every page, `page_size`, the cadence (`sweeps_per_day`), the per-series cap (`max_events_per_series_per_arm`) and the sibling tie-break are stated in the registration and match `forward_v2_rule.json`.
- [ ] **Dependence.** The per-series cap and the effective-N assumption are stated, and the series-level test is wired into the marked spot in `forward_v2.scorecard` (until then a complete cohort reports `SERIES_TEST_NOT_WIRED`).
- [ ] **Feasibility.** Supply and back-arm arrivals are measured with `research/feasibility/all_pages_supply.py` (two sweeps at least six hours apart) from the host that will run the cohort.
- [ ] **Host and terms.** The host reaches the API (check above) and the owner has decided that collecting from it is acceptable under Kalshi's terms and local rules.
- [ ] **Registration recorded.** The rule `status` no longer starts with `DRAFT`; `PROTOCOL`, `PROTOCOL_HASH` and `RULE_HASH` are set in `forward_v2.py`; `data/forward_v2/` is empty.
- [ ] **Dry run on the host.** `place --dry-run` in the container ends `"stopped": null` with the expected admission counts.
- [ ] **Operations working.** The two cron lines are installed, `DEADMAN_V2=1` is set, `python3 deploy/deadman.py --dry-run` is clean after the first runs, and `deploy/backup_journal.sh` logs `ok ... forward-v2-...` after the first entries.

## v0 runbook (history; do not follow)

Kept as written for the planned v0 re-host. Its commands call the retired v0
CLI, which exits 2.

Why: the forward paper run is the substrate's primary path (design §11 — Phase 1
was underpowered on the free host, so the evidence has to accumulate forward over
wall-clock). The laptop decommission on 2026-07-27 `bootout`'d all three launchd
agents; the scorecard has been frozen since the last manual reconcile on
**2026-08-13** at **123 / 200 resolved**. It only advances again with a 24/7 host.

Unlike the microstructure collector this is a **periodic batch job**, not a
daemon: `place` 3x/day, `reconcile` 1x/day, `digest` weekly. So there is no
`restart: always` service — host cron drives `docker compose run --rm`.

### Critical pre-check: carry the journal across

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

### Steps (v0)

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

### What this does NOT do

It does not re-open the Phase 1 rule question. The forward run continues under
`research/forward_rule.json` (`provisional-FLB-v0`), which is a PROVISIONAL rule,
not a Phase 1 survivor cell. Changing the rule — including narrowing the fade
band away from the 1c-median junk it is currently filling with — resets the
resolved count, so it is a decision to make *before* re-hosting, not after.
