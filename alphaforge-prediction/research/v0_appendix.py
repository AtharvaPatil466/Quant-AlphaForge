"""Settlements-only appendix to the frozen v0 forward record.

V1_FEASIBILITY_2026-12-04.md: the open v0 positions are reconciled into a
separate appendix that takes settlements only and no new entries, leaving
frozen_v0/ byte-for-byte untouched.

``reconcile`` reads the open entries from the frozen journal (hash-checked by
``read_frozen_journal``), fetches each market through the read-only
``KalshiClient``, and appends settlement records for resolved markets to
``<output-root>/v0_appendix/settlements.jsonl``. Settlement accounting is v0's
(``paper_trader.settle_entry``, entry fee only). It never writes entries,
never writes under frozen_v0/, paper/ or paper_v1/, and settles a ticker at
most once, so re-running adds nothing already recorded. The SHA-256 of every
frozen file is compared before and after the run.

    python -m research.v0_appendix reconcile [--dry-run] [--output-root PATH]
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from ingest import schema as S
from ingest.kalshi_client import KalshiAPIError, KalshiClient, RateLimitedError
from research.audit_forward_v0 import DIRECTORY as FROZEN_DIR
from research.audit_forward_v0 import read_frozen_journal
from research.paper_trader import (Journal, JournalEntry, SettlementRecord,
                                   settle_entry)

APPENDIX_DIR = "v0_appendix"
APPENDIX_FILE = "settlements.jsonl"

log = logging.getLogger("prediction.v0_appendix")


def open_v0_entries() -> dict[str, JournalEntry]:
    """Frozen v0 entries with no frozen settlement, keyed by ticker."""
    rows = read_frozen_journal()
    settled = {r["ticker"] for r in rows if r["kind"] == "settle"}
    return {r["ticker"]: JournalEntry(**r) for r in rows
            if r["kind"] == "entry" and r["ticker"] not in settled}


class AppendixJournal(Journal):
    """Append-only settlements of open v0 entries. Entries are refused.

    Loading fails on any line that is not a settlement of an open v0 entry,
    or that settles a ticker twice.
    """

    def __init__(self, path: Path, open_entries: dict[str, JournalEntry]):
        self.open_v0 = open_entries
        super().__init__(path)

    def _load(self) -> None:
        for number, line in enumerate(self.path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("kind") != "settle":
                raise ValueError(f"{self.path}:{number}: the appendix holds settlements only")
            self._check_new(record.get("ticker"))
            self._settlements[record["ticker"]] = SettlementRecord(**record)

    def _check_new(self, ticker: str | None) -> None:
        if ticker not in self.open_v0:
            raise ValueError(f"{ticker!r} is not an open v0 entry")
        if self.is_settled(ticker):
            raise ValueError(f"{ticker!r} is already settled in the appendix")

    def add_entry(self, entry: JournalEntry) -> None:
        raise ValueError("the v0 appendix takes settlements only")

    def add_settlement(self, record: SettlementRecord) -> None:
        self._check_new(record.ticker)
        super().add_settlement(record)


def settle(entry: JournalEntry, result: str, settlement_value: float) -> SettlementRecord:
    """v0 settlement accounting; a nonbinary settlement value needs adjudication."""
    if settlement_value != float(result == "yes"):
        raise ValueError(f"{entry.ticker}: nonbinary settlement value "
                         f"{settlement_value!r} for result {result!r}; adjudication required")
    return settle_entry(entry, result, settlement_value)


def _frozen_digests() -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(FROZEN_DIR.iterdir())}


def _appendix_path(output_root: Path) -> Path:
    path = output_root.resolve() / APPENDIX_DIR / APPENDIX_FILE
    if FROZEN_DIR.resolve() in path.parents:
        raise ValueError("the appendix must not be written under frozen_v0/")
    return path


@contextmanager
def exclusive_lock(directory: Path, dry_run: bool) -> Iterator[None]:
    """flock around the read-modify-write, as in forward_v1.main. A dry run
    creates no lock file because it writes nothing."""
    if dry_run:
        yield
        return
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _fetch_market(client: KalshiClient, ticker: str) -> dict[str, Any]:
    # Same single-market lookup as PaperTrader._fetch_market.
    body = client._get(f"/markets/{ticker}")  # noqa: SLF001
    market = body.get("market")
    return market if isinstance(market, dict) else body


def fatal_stop(error: KalshiAPIError) -> str | None:
    """Why a pass must stop, or None for a per-request error (a 4xx other than 429).

    status None: timeouts / connection errors / 5xx outlasted the client's
    retries. Stop on that or a 429 instead of paying the full backoff again for
    every remaining request.
    """
    if isinstance(error, RateLimitedError):
        return "rate_limited"
    return "unreachable" if error.status is None else None


def settle_resolved(journal: Journal, entries: dict[str, JournalEntry],
                    client: KalshiClient, settle: Callable[..., SettlementRecord],
                    dry_run: bool) -> dict[str, Any]:
    """Fetch each of ``entries`` not yet settled in ``journal``; settle the resolved ones.

    Shared by this appendix and research.forward_v2, which pass their own
    settlement accounting as ``settle``.
    """
    counts = Counter({key: 0 for key in (
        "already_settled", "settled_yes", "settled_no", "still_open",
        "resolved_other_result", "errors")})
    stopped = None
    for ticker, entry in sorted(entries.items()):
        if journal.is_settled(ticker):
            counts["already_settled"] += 1
            continue
        try:
            market = _fetch_market(client, ticker)
        except KalshiAPIError as error:
            stopped = fatal_stop(error)
            if stopped:
                log.error("stopping at %s (%s): %s", ticker, stopped, error)
                break
            log.warning("market fetch failed for %s: %s", ticker, error)
            counts["errors"] += 1
            continue
        status = str(market.get("status") or "").lower()
        result = str(market.get("result") or "").lower()
        if status not in S.RESOLVED_STATUSES:
            counts["still_open"] += 1
            continue
        if result not in S.VALID_RESULTS:
            log.warning("%s resolved with result %r; not settled", ticker, result)
            counts["resolved_other_result"] += 1
            continue
        value = S.to_float(market.get("settlement_value_dollars"),
                           default=float(result == "yes"))
        record = settle(entry, result, value)
        if not dry_run:
            journal.add_settlement(record)
        counts[f"settled_{result}"] += 1
    fetched = sum(counts[k] for k in ("settled_yes", "settled_no", "still_open", "resolved_other_result"))
    if stopped is None and counts["errors"] and not fetched:
        # Every fetch failed with a per-ticker 4xx (e.g. a 403 geo-block): the
        # pass learned nothing, so report it as failed rather than healthy.
        stopped = "all_failed"
        log.error("every market fetch failed (%d errors)", counts["errors"])
    unchecked = len(entries) - sum(counts.values())
    return {**counts, "unchecked": unchecked, "stopped": stopped}


def reconcile(output_root: Path, client: KalshiClient | None = None, *,
              dry_run: bool = False) -> dict[str, Any]:
    """Settle resolved open v0 entries into the appendix journal.

    ``dry_run`` fetches and counts but writes nothing. Raises if the frozen
    journal fails its recorded hash, if any frozen file changes during the
    run, if the appendix holds a foreign or duplicate record, or on a
    nonbinary settlement value.
    """
    path = _appendix_path(output_root)
    before = _frozen_digests()
    try:
        entries = open_v0_entries()
        with exclusive_lock(path.parent, dry_run):
            journal = AppendixJournal(path, entries)
            counts = settle_resolved(journal, entries, client or KalshiClient(), settle, dry_run)
    finally:
        if _frozen_digests() != before:
            raise RuntimeError("frozen_v0/ changed during the appendix run")
    return {"appendix": str(path), "dry_run": dry_run, "open_v0": len(entries),
            "appendix_settlements": len(journal.settlements), **counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Settlements-only appendix to the frozen v0 record.")
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("reconcile", help="Settle resolved open v0 entries into the appendix.")
    command.add_argument("--dry-run", action="store_true",
                         help="Fetch and report counts; write nothing.")
    command.add_argument("--output-root", type=Path, default=Path("data"),
                         help="Root holding v0_appendix/ (default: ./data)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    output = reconcile(args.output_root, dry_run=args.dry_run)
    print(json.dumps(output, indent=2, allow_nan=False))
    return 1 if output["stopped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
