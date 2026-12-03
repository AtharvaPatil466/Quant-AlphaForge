"""Shared fixtures for alphaforge-options tests.

The real SPY file (alphaforge-vix/data/etps/spy.parquet) is gitignored Yahoo
data, so CI never has it. ``synthetic_spy_parquet`` writes a seeded stand-in
with the same schema (9 columns, ``date`` index stored as timestamp[ms]) and
date span, so the VRP panel tests run everywhere without redistributing data.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

SPY_SEED = 20040326
SPY_START = "1993-01-29"           # first row of the real file
SPY_END = "2026-05-20"             # last row of the real file
SPY_FIRST_CLOSE = 43.96875
SPY_DAILY_DRIFT = 0.0003           # ~7.5%/yr
SPY_DAILY_VOL = 0.008              # ~12.7% annualized, near SPY's long-run median realized vol
SPY_MEAN_VOLUME = 80_000_000


def make_synthetic_spy(seed: int = SPY_SEED) -> pd.DataFrame:
    """Seeded GBM SPY panel matching the real parquet's columns and dtypes."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(SPY_START, SPY_END, name="date").astype("datetime64[ms]")
    log_ret = rng.normal(SPY_DAILY_DRIFT, SPY_DAILY_VOL, len(dates))
    log_ret[0] = 0.0
    close = SPY_FIRST_CLOSE * np.exp(np.cumsum(log_ret))
    open_ = close * np.exp(rng.normal(0.0, SPY_DAILY_VOL / 4, len(dates)))
    spread = np.abs(rng.normal(0.0, SPY_DAILY_VOL / 2, len(dates)))
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) * (1 + spread),
            "low": np.minimum(open_, close) * (1 - spread),
            "close": close,
            "adj_close": close,
            "volume": rng.poisson(SPY_MEAN_VOLUME, len(dates)).astype("int64"),
            "dividends": 0.0,
            "stock_splits": 0.0,
            "capital_gains": 0.0,
        },
        index=dates,
    )


@pytest.fixture(scope="session")
def synthetic_spy_parquet(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("etps") / "spy.parquet"
    make_synthetic_spy().to_parquet(path)
    return path
