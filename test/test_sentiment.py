"""市场温度/恐慌度测试（合成数据，不访问网络）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from indexval.compute.sentiment import market_heat, sell_pressure


def _series(values: np.ndarray, start: str = "2020-01-01") -> pd.Series:
    dates = pd.bdate_range(start, periods=len(values))
    return pd.Series(values, index=dates, dtype=float)


def test_market_heat_range_and_direction() -> None:
    rng = np.random.default_rng(3)
    normal = rng.lognormal(mean=10.0, sigma=0.3, size=800)
    hot = normal.copy()
    hot[-30:] *= 5.0
    normal_score, normal_parts = market_heat(_series(normal), window_days=30)
    hot_score, hot_parts = market_heat(_series(hot), window_days=30)
    assert normal_score is not None and hot_score is not None
    assert 1 <= normal_score <= 100
    assert 1 <= hot_score <= 100
    assert hot_score > normal_score
    assert "percentile" in normal_parts
    assert "activity_mean" in hot_parts


def test_sell_pressure_ratio() -> None:
    dates = pd.bdate_range("2024-01-01", periods=40)
    activity = pd.Series(100.0, index=dates)
    returns = pd.Series(0.0, index=dates)
    returns.iloc[-30:] = 0.01
    returns.iloc[-10:] = -0.01  # 10 天下跌，20 天上涨，各 100 成交
    score, parts = sell_pressure(activity, returns, window_days=30)
    assert score is not None
    assert score == pytest.approx(100.0 * 10 / 30)
    assert parts["sell_share"] == pytest.approx(100.0 * 10 / 30)

    activity2 = activity.copy()
    activity2.iloc[-10:] = 300.0  # 下跌日成交额更大
    score2, parts2 = sell_pressure(activity2, returns, window_days=30)
    assert score2 is not None
    assert score2 > score
    assert parts2["sell_share"] > parts["sell_share"]


def test_sentiment_short_history_returns_none() -> None:
    scores = [market_heat(_series(np.ones(40)), window_days=30)[0],
              sell_pressure(_series(np.ones(5)), _series(np.zeros(5)), window_days=30)[0]]
    assert scores == [None, None]
