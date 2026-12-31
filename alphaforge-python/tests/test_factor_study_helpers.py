"""Unit tests for the new factor_study helpers (C4, D2, D4)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.factor_study import (
    build_factor_panels,
    prepare_analysis_returns,
    quintile_backtest,
    quintile_backtest_from_returns,
    quintile_leg_targets,
    sector_neutralize,
    split_train_test,
    slice_metrics,
)


@pytest.fixture
def toy_panel():
    """Deterministic 600-day × 12-ticker OHLCV panel — enough to exercise
    the 252-day momentum + 60-day rolling-regression windows."""
    rng = np.random.default_rng(0)
    n, k = 600, 12
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    tickers = [f"T{i}" for i in range(k)]
    drift = rng.uniform(-0.0005, 0.001, size=k)
    shocks = rng.normal(0, 0.015, size=(n, k))
    log_rets = shocks + drift
    prices = pd.DataFrame(100.0 * np.exp(np.cumsum(log_rets, axis=0)),
                          index=idx, columns=tickers)
    volume = pd.DataFrame(rng.uniform(1e6, 5e6, size=(n, k)),
                          index=idx, columns=tickers)
    return prices, volume


class TestBuildFactorPanelsExpanded:
    def test_all_nine_factors_present(self, toy_panel):
        close, vol = toy_panel
        panels = build_factor_panels(close, vol)
        assert set(panels) == {
            "Momentum (12-1)", "Mean Reversion (5d)", "Volume Surge",
            "RSI Divergence", "Earnings Drift",
            "Amihud Illiquidity", "Idiosyncratic Volatility",
            "Residual Reversal (5d)", "Low Volatility",
        }

    def test_new_panels_shape_and_finiteness(self, toy_panel):
        close, vol = toy_panel
        panels = build_factor_panels(close, vol)
        for name in ("Amihud Illiquidity", "Idiosyncratic Volatility",
                     "Residual Reversal (5d)"):
            p = panels[name]
            assert p.shape == close.shape
            # After the longest window (252 for momentum, 60 for IVOL/RR),
            # the last 200 rows should be populated.
            tail = p.iloc[-200:]
            assert tail.notna().to_numpy().mean() > 0.9, name

    def test_ivol_is_non_positive(self, toy_panel):
        """IVOL is negated annualized vol; valid values are ≤ 0."""
        close, vol = toy_panel
        ivol = build_factor_panels(close, vol)["Idiosyncratic Volatility"]
        vals = ivol.dropna(how="all").to_numpy()
        finite = vals[np.isfinite(vals)]
        assert (finite <= 1e-9).all()


class TestSectorNeutralize:
    def test_sector_means_are_zero(self, toy_panel):
        close, vol = toy_panel
        sector_map = {t: ("A" if i < 6 else "B")
                      for i, t in enumerate(close.columns)}
        mom = (close.shift(21) - close.shift(252)) / close.shift(252)
        neut = sector_neutralize(mom, sector_map)
        # Pick a date well into the window
        row = neut.iloc[-5]
        a_cols = [c for c in row.index if sector_map[c] == "A"]
        b_cols = [c for c in row.index if sector_map[c] == "B"]
        assert row[a_cols].mean() == pytest.approx(0.0, abs=1e-10)
        assert row[b_cols].mean() == pytest.approx(0.0, abs=1e-10)

    def test_singleton_sector_is_passthrough(self, toy_panel):
        """A sector with < 2 tickers can't be demeaned and is left alone."""
        close, vol = toy_panel
        # Put one ticker in its own sector
        sector_map = {t: ("A" if t != "T0" else "SOLO")
                      for t in close.columns}
        mom = (close.shift(21) - close.shift(252)) / close.shift(252)
        neut = sector_neutralize(mom, sector_map)
        pd.testing.assert_series_equal(neut["T0"], mom["T0"])


class TestTrainTestSplit:
    def test_cut_respects_embargo(self):
        idx = pd.date_range("2020-01-01", periods=2000, freq="B")
        s = pd.Series(np.arange(len(idx), dtype=float), index=idx)
        parts = split_train_test(s, oos_start="2024-01-02", embargo_days=21)
        assert parts["train"].index.max() < pd.Timestamp("2024-01-02")
        assert parts["test"].index.min() >= pd.Timestamp("2024-01-02")
        # Calendar embargo: train end at least ~42 calendar days before test start
        gap_days = (parts["test"].index.min() - parts["train"].index.max()).days
        assert gap_days >= 30

    def test_slice_metrics_on_known_series(self):
        # Constant positive return → positive Sharpe, no drawdown
        r = pd.Series([0.001] * 300)
        m = slice_metrics(r)
        assert m["n_days"] == 300
        assert m["max_drawdown"] == pytest.approx(0.0, abs=1e-12)
        assert m["ann_return"] > 0.0


class TestQuintileTies:
    def test_tied_scores_rank_in_column_order(self):
        # RSI's warm-up rows used to score every ticker 0. numpy's default quicksort
        # orders ties differently on Linux x86 (CI) and macOS arm64, which
        # once made the CI pinned-input check fail on Linux only.
        tickers = [f"T{i:02d}" for i in range(50)]
        factor = pd.DataFrame(0.0, index=pd.bdate_range("2020-01-01", periods=1), columns=tickers)
        long, short, _ = quintile_leg_targets(factor, holding_period=21)
        assert list(short.columns[short.iloc[0] > 0]) == tickers[:10]
        assert list(long.columns[long.iloc[0] > 0]) == tickers[-10:]


class TestRsiWarmup:
    def test_incomplete_window_is_not_scored_or_ranked(self):
        # A window without 14 changes used to fall through to RSI 50 (score 0),
        # so a new listing or a name with a recent missing close was ranked.
        days = pd.bdate_range("2021-01-01", periods=40)
        steps = np.where(np.arange(40) % 2, -0.01, 0.02)
        close = pd.DataFrame(
            {f"T{i:02d}": 100 * np.cumprod(1 + steps * (1 + i / 10)) for i in range(13)},
            index=days,
        )
        close.iloc[:30, 0] = np.nan  # lists on day 30
        close.iloc[33, 1] = np.nan   # one missing close inside the window
        volume = pd.DataFrame(1e6, index=days, columns=close.columns)
        rsi = build_factor_panels(close, volume)["RSI Divergence"]
        dt = days[35]
        assert rsi.iloc[:14].isna().all().all()
        assert rsi.loc[dt, ["T00", "T01"]].isna().all()
        assert rsi.loc[dt].drop(["T00", "T01"]).gt(0).all()
        _, short, _ = quintile_leg_targets(rsi.loc[[dt]], holding_period=21)
        assert not short.loc[dt, ["T00", "T01"]].any()


class TestResidualizedStudyPath:
    def test_quintile_backtest_from_returns_matches_close_path(self, toy_panel):
        close, _ = toy_panel
        factor = close.pct_change(21)
        from_close = quintile_backtest(factor, close, holding_period=21)
        from_returns = quintile_backtest_from_returns(
            factor,
            close.pct_change(),
            holding_period=21,
        )
        for key in ("q5", "q1", "long_short_gross", "long_short_net", "turnover"):
            pd.testing.assert_series_equal(from_close[key], from_returns[key])

    def test_prepare_analysis_returns_residualizes_against_reference(self, toy_panel, tmp_path):
        close, _ = toy_panel
        idx = close.index
        reference = pd.DataFrame(
            {
                "date": idx,
                "MKT": np.linspace(-0.01, 0.01, len(idx)),
                "SMB": np.sin(np.arange(len(idx)) / 17.0) * 0.005,
                "HML": np.cos(np.arange(len(idx)) / 19.0) * 0.004,
                "RMW": np.sin(np.arange(len(idx)) / 23.0) * 0.003,
                "CMA": np.cos(np.arange(len(idx)) / 29.0) * 0.003,
                "UMD": np.sin(np.arange(len(idx)) / 31.0) * 0.004,
            }
        )
        path = tmp_path / "reference.csv"
        reference.to_csv(path, index=False)

        residual, loaded = prepare_analysis_returns(
            close,
            residualize=True,
            reference_factor_path=str(path),
            window=60,
            min_obs=40,
        )

        assert loaded is not None
        assert residual.shape == close.shape
        tail_fill = residual.iloc[-200:].notna().to_numpy().mean()
        assert tail_fill > 0.8
