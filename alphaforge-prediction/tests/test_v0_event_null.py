"""The afgauntlet exact nulls reproduce the 2026-12-03 v0 correction note.

FORWARD_V0_CORRECTION_2026-12-03.md: across 117 settled longshots in 31
events zero resolved YES; P(zero wins) is .04830 for independent contracts,
.02485 for mutually exclusive siblings and .22763 for nested siblings.
"""
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pytest

_AFG = Path(__file__).resolve().parent.parent.parent / "alphaforge-gauntlet"
if str(_AFG) not in sys.path:
    sys.path.insert(0, str(_AFG))

from afgauntlet.binary import (fair_win_count_probability,  # noqa: E402
                               grouped_zero_win_probability, max_event_share)
from research.audit_forward_v0 import read_frozen_journal  # noqa: E402
from research.forward_v1 import fair_count_probability  # noqa: E402


def _settled_pairs():
    rows = read_frozen_journal()
    entries = {r["ticker"]: r for r in rows if r["kind"] == "entry"}
    return [(entries[r["ticker"]], r) for r in rows if r["kind"] == "settle"]


def test_frozen_v0_zero_win_probabilities_match_correction_note():
    longshots = defaultdict(list)
    wins = 0
    for entry, settlement in _settled_pairs():
        if entry["side"] == "no":
            longshots[entry["event_ticker"]].append(entry["implied_prob"])
            wins += settlement["outcome_yes"]
    flat = [p for ps in longshots.values() for p in ps]
    assert (len(flat), len(longshots), wins) == (117, 31, 0)

    mass, tail = fair_win_count_probability(flat, wins)
    assert round(mass, 5) == pytest.approx(.04830)
    assert tail == mass
    assert round(grouped_zero_win_probability(longshots, "exclusive"), 5) == pytest.approx(.02485)
    assert round(grouped_zero_win_probability(longshots, "nested"), 5) == pytest.approx(.22763)


def test_frozen_v0_settled_event_concentration():
    events = [entry["event_ticker"] for entry, _ in _settled_pairs()]
    assert max_event_share(events) == ("KXNEXTODNI-29", pytest.approx(23 / 123))


def test_afgauntlet_count_probability_agrees_with_forward_v1():
    rng = np.random.default_rng(0)
    for _ in range(200):
        p = rng.uniform(0, 1, size=rng.integers(1, 40))
        wins = int(rng.integers(0, p.size + 1))
        assert fair_win_count_probability(p, wins) == pytest.approx(
            fair_count_probability(p, wins), rel=1e-12, abs=1e-15)
