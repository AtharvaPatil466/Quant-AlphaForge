"""Run the unmodified research/factor_study.py on a pinned synthetic panel.

Why: the real factor study reads the ~190 MB yfinance parquet store under
data/quarantine/market/ (plus PIT artifacts), none of which is in git, so CI
cannot rebuild the headline artifact. This swaps ONLY the data loader for a
deterministic panel from the repo's own Mulberry32 GBM generator (legacy
50-name universe, seed 42) and runs factor_study.main() end to end, writing
alphaforge-python/research/out/factor_study_results.json.

Limit: this catches numerical drift in the factor-study code path and its
dependencies. It does NOT check the headline numbers on real market data.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "alphaforge-python"))
# Read at import time by factor_study, so set before importing it.
os.environ["ALPHAFORGE_FACTOR_STUDY_UNIVERSE_MODE"] = "legacy"
os.environ["ALPHAFORGE_FACTOR_STUDY_RESIDUALIZE"] = "0"

import pandas as pd  # noqa: E402

from data.synthetic import generate_prices  # noqa: E402
from research import factor_study as fs  # noqa: E402

SEED = 42


def synthetic_panel(universe_mode: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    dates = pd.bdate_range(fs.STUDY_START, fs.STUDY_END)
    closes, volumes = {}, {}
    for ticker in fs.ALL_REAL_TICKERS:
        closes[ticker], volumes[ticker] = generate_prices(ticker, len(dates) - 1, seed=SEED)
    marks = pd.DataFrame(closes, index=dates)
    return marks, pd.DataFrame(volumes, index=dates), marks


if __name__ == "__main__":
    fs.load_study_panels = synthetic_panel
    fs.main()
