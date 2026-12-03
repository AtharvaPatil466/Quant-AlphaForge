import numpy as np
import pandas as pd
import pytest

from data.market.pit.history import PitFieldPanel
from research import factor_study as fs


def test_short_membership_and_removal_prices(monkeypatch):
    days = pd.bdate_range("2021-01-01", periods=270)
    raw = pd.DataFrame({"short_stay": np.arange(270.) + 100}, index=days)
    member = raw.notna()
    member.iloc[-3:] = False
    close = raw.where(member)
    raw.iloc[-2] = np.nan
    def field_panel(**kwargs):
        assert kwargs.get("min_rows", 1) == 1
        return PitFieldPanel(kwargs["field"], raw, close, member, raw.notna())
    monkeypatch.setattr(fs, "load_pit_field_panel", field_panel)
    scores, volume, marks = fs.load_study_panels("pit")
    factors = fs.build_factor_panels(scores, volume)
    assert pd.notna(factors["Momentum (12-1)"].iloc[-4, 0])
    assert all(signal.iloc[-3:].isna().all().all() for signal in factors.values())
    returns, _ = fs.prepare_analysis_returns(marks, residualize=False)
    assert returns.iloc[-3, 0] == pytest.approx(raw.iloc[-3, 0] / raw.iloc[-4, 0] - 1)
    assert pd.isna(returns.iloc[-2, 0])
    assert returns.iloc[-1, 0] == pytest.approx(raw.iloc[-1, 0] / raw.iloc[-3, 0] - 1)
