"""Zero-alpha controls and stock-level accounting for the signed combination."""
import numpy as np
import pandas as pd
import pytest

from research.factor_study import ann_sharpe, rebalance_cost
from research.phase5_combine import combined_returns, factor_books, mv_weights


def test_zero_alpha_rebalance_reproduction():
    """Seeded independent scores and returns reproduce the legacy cost credit."""
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2016-01-04", periods=2520)
    returns = pd.DataFrame(rng.normal(0, .012, (len(dates), 50)), index=dates)
    factors = {str(i): pd.DataFrame(rng.normal(size=returns.shape), index=dates)
               for i in range(5)}
    credits = []
    for horizon in [21, 63, 126]:
        targets, gross = factor_books(factors, returns, horizon)
        legacy_net = gross.copy()
        for name, book in targets.items():
            held = book.reindex(dates).ffill()
            turnover = held.diff().abs().sum(axis=1)
            legacy_net[name] -= rebalance_cost(turnover)
        # Original study dropped the first trade before fitting.
        legacy_net = legacy_net.iloc[1:]
        legacy_w = mv_weights(legacy_net)
        legacy = (legacy_net * legacy_w).sum(axis=1)
        same_gross = (gross * legacy_w).sum(axis=1)
        credits.append(ann_sharpe(legacy.loc["2022":]) - ann_sharpe(same_gross.loc["2022":]))
        assert ann_sharpe(legacy.loc["2022":]) > 0
        w = mv_weights(gross)
        actual = combined_returns(targets, w, returns)
        np.testing.assert_array_less(actual.to_numpy(), (gross @ w).to_numpy() + 1e-12)
    # Isolate the bias from the finite-sample OOS gross-return noise.
    assert credits[0] > 2 and credits[0] > credits[1] > credits[2] > 0


def test_flat_alpha_short_book_and_crossed_sleeves():
    # A fixed zero-mean spread with alternating outcomes has genuine variance.
    # Its only cost is at entry. A short sleeve pays exactly the same charge.
    dates = pd.bdate_range("2022-01-03", periods=2001)
    returns = pd.DataFrame({"a": np.r_[0., np.tile([.01, -.01], 1000)],
                            "b": 0.}, index=dates)
    book = pd.DataFrame([[1., -1.]], columns=returns.columns, index=dates[:1])
    targets = {"one": book}
    net = combined_returns(targets, pd.Series({"one": -1.}), returns)
    assert net.iloc[0] == pytest.approx(-(.0003 * 2 + .001 * 2 ** 2))
    assert ann_sharpe(net) == pytest.approx(0., abs=.005)
    # Exact crosses trade no stock, incur no costs and earn no P&L.
    offset_net = combined_returns({**targets, "two": book},
                                  pd.Series({"one": -.5, "two": .5}), returns)
    assert (offset_net == 0.).all()


def test_volcap_costs_use_scaled_notional():
    dates = pd.bdate_range("2022-01-03", periods=3)
    returns = pd.DataFrame(0., index=dates, columns=["a", "b"])
    book = pd.DataFrame([[1., -1.], [-1., 1.]], columns=returns.columns, index=dates[:2])
    scaled = combined_returns({"s": book}, pd.Series({"s": 2.}), returns)
    assert scaled.iloc[1] == pytest.approx(-(.0003 * 8 + .001 * 8 ** 2))


def test_training_ic_cannot_observe_oos_returns():
    from research.phase5_combine import IC_HORIZON, TRAIN_END, training_forward_labels

    dates = pd.bdate_range("2021-10-01", "2022-02-28")
    returns = pd.DataFrame({"stock": .001}, index=dates)
    labels = training_forward_labels(returns)
    returns.loc["2022":] = .99
    pd.testing.assert_frame_equal(labels, training_forward_labels(returns))
    assert labels.index[-1] == pd.Timestamp(TRAIN_END)
    assert labels.tail(IC_HORIZON).isna().all().all()
    assert labels.iloc[-IC_HORIZON - 1, 0] == pytest.approx(1.001 ** IC_HORIZON - 1)
