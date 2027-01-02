"""v2 dependence power study: exact CDF, cohort structure, ICC calibration, size."""
import numpy as np
import pytest

from afgauntlet.binary import fair_win_count_probability, series_capped_win_test
from power import run_v2_dependence_power as v2


def test_pb_cdf_matches_afgauntlet():
    rng = np.random.default_rng(0)
    levels = v2.HALF_CENTS
    for n in (1, 7, 60, 301):
        counts = np.bincount(rng.integers(0, levels.size, n), minlength=levels.size)
        cdf = v2.pb_cdf(counts, levels)[0]
        probs = np.repeat(levels, counts)
        for k in (0, n // 10, n // 3, n):
            assert cdf[k] == pytest.approx(fair_win_count_probability(probs, k)[1], abs=1e-12)


def test_lower_cdf_matches_dft_cdf():
    rng = np.random.default_rng(2)
    for n in (5, 90, 700):
        counts = np.bincount(rng.integers(0, 30, n), minlength=30)
        for probs in (v2.HALF_CENTS, v2.true_rates(v2.HALF_CENTS, "absolute")):
            upto = int(np.ceil(counts @ v2.HALF_CENTS))
            assert v2.lower_cdf(counts, probs, upto) == pytest.approx(
                v2.pb_cdf(counts, probs)[0][: upto + 1], abs=1e-12)


def test_assign_series_caps_and_fills():
    sizes = np.array([[3, 1, 4, 2, 5, 9, 1, 1, 1, 1]])
    ser, taken = v2.assign_series(sizes, 2, 6)
    assert ser.tolist() == [[0, 0, 1, 2, 2, 3]]
    assert taken.tolist() == [[2, 1, 2, 1, 0, 0, 0, 0, 0, 0]]     # last series truncated
    ser, taken = v2.assign_series(sizes, None, 6)
    assert ser.tolist() == [[0, 0, 0, 1, 2, 2]] and taken.sum() == 6
    assert v2.assign_series(sizes, 1, 6)[0].tolist() == [list(range(6))]
    with pytest.raises(ValueError, match="fill"):
        v2.assign_series(sizes[:, :2], None, 6)


@pytest.mark.parametrize("icc", [0.05, 0.20])
def test_latent_correlation_hits_outcome_icc(icc):
    levels, weights = v2.PRICE_MIXES["uniform"]
    r = v2.latent_correlation(levels, weights, icc)
    assert v2.outcome_icc(levels, weights, r) == pytest.approx(icc, abs=1e-9)
    # Monte Carlo pairs from one series: E[cov] / E[var] should match.
    rng = np.random.default_rng(1)
    m = 400_000
    p = rng.choice(levels, size=(m, 2), p=weights)
    latent = np.sqrt(r) * rng.standard_normal((m, 1)) + np.sqrt(1 - r) * rng.standard_normal((m, 2))
    y = latent < v2.thresholds(p.ravel()).reshape(m, 2)
    assert y.mean(axis=0) == pytest.approx([p.mean()] * 2, abs=3e-3)   # marginals are fair
    cov = ((y[:, 0] - p[:, 0]) * (y[:, 1] - p[:, 1])).mean()
    assert cov / (p * (1 - p)).mean() == pytest.approx(icc, abs=0.01)


def test_expected_mix_power_reproduces_v1():
    assert v2.exact_power([0.15], [1.0], 1500) == pytest.approx((197, 0.02194, 0.91646), abs=5e-6)
    # Stage 3 memo, .15 vs .12: 80% first 1,031 / stable 1,089; 90% first 1,374 / stable 1,424.
    assert v2.required_n([0.15], [1.0]) == {"80": {"first": 1031, "stable": 1089},
                                            "90": {"first": 1374, "stable": 1424}}
    assert v2.expected_counts([0.5, 0.3, 0.2], 7).tolist() == [4, 2, 1]


def test_absolute_alternative_reproduces_v1_planning_numbers():
    # v1 addendum, .10 vs .07 at N = 1,500: critical count <= 127, size .02438, power .98685.
    assert v2.exact_power([0.10], [1.0], 1500, "absolute") == pytest.approx(
        (127, 0.02438, 0.98685), abs=5e-6)
    # Stage 3 memo: .10 vs .07 stays above 80% from 742 events and above 90% from 964.
    req = v2.required_n([0.10], [1.0], "absolute")
    assert (req["80"]["stable"], req["90"]["stable"]) == (742, 964)
    # At .15 the absolute and relative alternatives coincide (.12).
    assert v2.exact_power([0.15], [1.0], 1100, "absolute") == v2.exact_power([0.15], [1.0], 1100)
    # Prices at or below the shift can never win under the absolute alternative.
    assert v2.true_rates([0.02, 0.03, 0.10], "absolute") == pytest.approx([0.0, 0.0, 0.07])
    assert np.isneginf(v2.thresholds([0.0])[0])
    with pytest.raises(ValueError):
        v2.true_rates([0.1], "bogus")


def test_simulated_pb_matches_series_capped_win_test():
    levels, weights = v2.PRICE_MIXES["uniform"]
    rng = np.random.default_rng(5)
    n = 200
    lev = rng.choice(levels.size, size=n, p=weights)
    p = levels[lev]
    y = rng.random(n) < p
    ser, _ = v2.assign_series(v2.draw_sizes("heavy", rng, (1, n)), 3, n)
    tail = v2.pb_cdf(np.bincount(lev, minlength=levels.size), levels)[0][int(y.sum())]
    res = series_capped_win_test(p, y.astype(int), ser[0], cap=3)
    assert res["n_dropped"] == 0
    assert res["p_value"] == pytest.approx(tail, abs=1e-12)


def test_small_run_size_behaviour():
    levels, weights = v2.PRICE_MIXES["high"]
    latent_r = [v2.latent_correlation(levels, weights, icc) for icc in (0.0, 0.20)]
    hits, struct = v2.simulate(levels, weights, 300, 400, "test", latent_r)
    pb = v2.TESTS.index("pb")
    heavy, uncapped = v2.SCENARIOS.index("heavy"), v2.CAPS.index(None)
    # ICC 0: the exact test rejects the same cohorts whatever the cap or scenario.
    assert np.all(hits[pb, :, :, :, 0] == hits[pb, :, 0, 0, 0][:, None, None])
    # Cap 1 is one event per series: size near alpha at any ICC.
    assert hits[pb, 0, :, 0, :].max() / 400 < 0.06
    # Heavy concentration without a cap breaks the independent-events test.
    assert hits[pb, 0, heavy, uncapped, 1] / 400 > 0.15
    # The alternative is rejected more often than the null, and uncapping uses fewer series.
    assert np.all(hits[pb, 1, :, 0, :] > hits[pb, 0, :, 0, :])
    # Shared draws: p - .03 <= 0.8 p below .15, so absolute wins are a subset of relative ones
    # and the exact test rejects every cohort the relative case rejects.
    rel, ab = v2.ALTERNATIVES.index("relative") + 1, v2.ALTERNATIVES.index("absolute") + 1
    assert np.all(hits[pb, ab] >= hits[pb, rel])
    assert struct[heavy, uncapped, 0] < struct[heavy, 0, 0] == 300 * 400
