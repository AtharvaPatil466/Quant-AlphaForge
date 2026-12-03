import json

import numpy as np
import pytest

import afgauntlet as g
from reports.equity_calibration import HERE, audit, bootstrap_moments, empirical_dsr


def test_historical_deflation_and_constant_block_bootstrap():
    snapshot = json.loads((HERE / "equity_2026_05_gate_inputs.json").read_text())
    trials, data = audit(snapshot)
    assert len(trials) == 24
    assert empirical_dsr(2.4, 502, trials, 24) == pytest.approx(
        g.deflated_sharpe_ratio_from_trials(2.4, 502, trials), abs=1e-12
    )
    assert len(data["historical_rows"]) == 26
    assert data["grid_flips_vs_analytic_of_96"]["mixed"] == 13
    means, stds = bootstrap_moments(np.full(200, 2.), 75, np.random.default_rng(1))
    np.testing.assert_array_equal(means, np.full(75, 2.))
    np.testing.assert_array_equal(stds, np.zeros(75))
