"""Stage 3 MDE grid: shared draws give power that rises with Sharpe and falls with trials."""
import numpy as np
import pytest

from power import run_mde_grid as grid


def test_power_monotone_in_sharpe_and_trials():
    noise = np.random.default_rng(1).standard_t(5, size=3000) * 0.01
    hits = grid.simulate(noise, [504, 504], (1, 28), 30, np.random.default_rng(2))
    assert np.all(np.diff(hits, axis=1) >= 0)
    assert np.all(hits[0] >= hits[1])
    assert hits[0, 0] == 0 and hits[0, -1] == 30


def test_mde_interpolates_and_flags_unreached():
    rates = np.clip(grid.GRID / 2, 0, 1)
    assert grid.mde(rates, 0.8) == pytest.approx(1.6)
    assert np.isnan(grid.mde(rates * 0.5, 0.8))
    with pytest.raises(ValueError, match="monotone"):
        grid.mde(rates[::-1], 0.8)
