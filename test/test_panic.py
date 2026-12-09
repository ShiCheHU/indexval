"""市场恐慌度测试（合成数据，不访问网络）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from indexval.compute.panic import market_panic


def _series(returns: np.ndarray, start: str = "2020-01-01") -> pd.Series:
    dates = pd.bdate_range(start, periods=len(returns))
    return pd.Series(100.0 * np.cumprod(1.0 + returns), index=dates)


def test_panic_score_range_and_components() -> None:
    rng = np.random.default_rng(7)
    returns = rng.normal(0.0003, 0.008, 800)
    score, parts = market_panic(_series(returns))
    assert score is not None
    assert 1 <= score <= 100
    assert set(parts) == {
        "momentum",
        "volatility",
        "drawdown",
        "distance_from_high",
    }
    assert all(0 <= value <= 100 for value in parts.values())


def test_crash_has_higher_panic_than_stable_market() -> None:
    rng = np.random.default_rng(11)
    stable = rng.normal(0.0004, 0.006, 800)
    crash = rng.normal(0.0004, 0.006, 800)
    # 最近 40 个交易日持续下跌并放大波动
    crash[-40:] = rng.normal(-0.015, 0.025, 40)
    stable_score, _ = market_panic(_series(stable))
    crash_score, _ = market_panic(_series(crash))
    assert stable_score is not None and crash_score is not None
    assert crash_score > stable_score


def test_panic_short_history_returns_none() -> None:
    score, parts = market_panic(_series(np.zeros(50)))
    assert score is None
    assert parts == {}
