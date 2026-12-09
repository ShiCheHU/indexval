"""风险指标测试。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from indexval.compute.risk import (
    annualized_volatility,
    cagr,
    current_drawdown,
    drawdown_series,
    max_drawdown,
    rolling_volatility,
    sharpe_ratio,
    to_returns,
)


def _prices(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values), freq="D"))


def test_drawdown() -> None:
    prices = _prices([100, 120, 90, 110])
    dd = drawdown_series(prices)
    assert dd.tolist() == pytest.approx([0, 0, -0.25, 110 / 120 - 1])
    assert max_drawdown(prices) == pytest.approx(0.25)
    assert current_drawdown(prices) == pytest.approx(110 / 120 - 1)


def test_returns_and_volatility() -> None:
    prices = _prices([100, 101, 102.01, 103.0301])
    returns = to_returns(prices)
    assert returns.tolist() == pytest.approx([0.01, 0.01, 0.01])
    assert annualized_volatility(returns) == pytest.approx(0.0)


def test_sharpe_zero_vol_nan() -> None:
    returns = pd.Series([0.01, 0.01, 0.01])
    assert math.isnan(sharpe_ratio(returns, risk_free_annual_pct=1.8))


def test_cagr_over_one_year() -> None:
    prices = pd.Series([100.0, 110.0], index=pd.to_datetime(["2025-01-01", "2026-01-01"]))
    assert cagr(prices) == pytest.approx(0.10, abs=0.002)


def test_rolling_volatility_length() -> None:
    rng = np.random.default_rng(3)
    returns = pd.Series(rng.normal(0, 0.01, 300))
    result = rolling_volatility(returns, window=60)
    assert len(result) == len(returns)
    assert math.isnan(result.iloc[0])
    assert np.isfinite(result.iloc[-1])


def test_window_drawdown_and_recovery() -> None:
    from indexval.compute.risk import drawdown_recovery, max_drawdown_window

    dates = pd.bdate_range("2026-01-01", periods=5)
    prices = pd.Series([100.0, 120.0, 90.0, 100.0, 130.0], index=dates)
    assert max_drawdown_window(prices, days=5) == pytest.approx(0.25)
    recovery = drawdown_recovery(prices, lookback_days=5)
    assert recovery["status"] == "已修复"
    assert recovery["max_drawdown_pct"] == pytest.approx(25.0)
    assert recovery["recovery_days"] == 2

    unrecovered = pd.Series([100.0, 120.0, 90.0, 100.0], index=dates[:4])
    recovery2 = drawdown_recovery(unrecovered, lookback_days=4)
    assert recovery2["status"] == "修复中"
    assert recovery2["recovery_days"] == 1


def test_rolling_drawdown_uses_window_high() -> None:
    from indexval.compute.risk import rolling_drawdown

    dates = pd.bdate_range("2026-01-01", periods=4)
    prices = pd.Series([100.0, 120.0, 90.0, 100.0], index=dates)
    drawdown = rolling_drawdown(prices, window_days=4)
    assert drawdown.tolist() == pytest.approx([0.0, 0.0, -0.25, -1 / 6])
