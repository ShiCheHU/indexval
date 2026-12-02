"""盈利增速测试。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from indexval.compute.growth import clamp_growth, trailing_cagr


def test_trailing_cagr_constant_growth() -> None:
    dates = pd.date_range("2010-01-31", periods=61, freq="ME")
    values = pd.Series(100.0 * (1.10 ** (np.arange(61) / 12.0)), index=dates)
    growth = trailing_cagr(values, years=5, min_years=2)
    assert growth.iloc[-1] == pytest.approx(10.0, abs=0.05)
    assert math.isnan(growth.iloc[0])


def test_trailing_cagr_uses_available_window_when_short() -> None:
    dates = pd.date_range("2023-01-31", periods=37, freq="ME")  # 3 years
    values = pd.Series(100.0 * (1.08 ** (np.arange(37) / 12.0)), index=dates)
    growth = trailing_cagr(values, years=5, min_years=2)
    assert growth.iloc[-1] == pytest.approx(8.0, abs=0.05)


def test_trailing_cagr_negative_values_nan() -> None:
    dates = pd.date_range("2020-01-31", periods=37, freq="ME")
    values = pd.Series(np.linspace(-100, 100, 37), index=dates)
    growth = trailing_cagr(values, years=2, min_years=2)
    assert growth.notna().sum() == 0


def test_clamp_growth() -> None:
    values = pd.Series([-5.0, 5.0, 25.0])
    clamped = clamp_growth(values, low=0, high=15)
    assert clamped.tolist() == [0.0, 5.0, 15.0]
