"""历史分位与分位带测试。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from indexval.compute.percentile import (
    cheap_percentile,
    latest_percentile,
    percentile_series,
    rolling_quantile_bands,
    zscore,
)


def _series(values: list[float], start: str = "2026-01-01", freq: str = "D") -> pd.Series:
    index = pd.date_range(start, periods=len(values), freq=freq)
    return pd.Series(values, index=index, dtype=float)


def test_latest_percentile_basic() -> None:
    s = _series([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert latest_percentile(s, value=5) == pytest.approx(50)
    assert latest_percentile(s, value=10) == pytest.approx(100)
    assert latest_percentile(s, value=0) == pytest.approx(0)


def test_latest_percentile_window_excludes_old_spike() -> None:
    s = pd.Series(
        [100.0, 10.0, 10.0],
        index=pd.to_datetime(["2020-01-01", "2021-06-01", "2022-05-01"]),
    )
    assert latest_percentile(s, value=10) == pytest.approx(200 / 3)
    assert latest_percentile(s, value=10, window_years=1) == pytest.approx(100)


def test_cheap_percentile_direction() -> None:
    assert cheap_percentile(30, higher_is_cheaper=False) == pytest.approx(70)
    assert cheap_percentile(30, higher_is_cheaper=True) == pytest.approx(30)
    assert math.isnan(cheap_percentile(float("nan"), higher_is_cheaper=True))


def test_percentile_series() -> None:
    s = _series(list(np.arange(1, 401, dtype=float)))
    result = percentile_series(s, window_years=1, min_periods=30)
    assert len(result) == len(s)
    assert result.iloc[-1] == pytest.approx(100)


def test_rolling_quantile_bands_order() -> None:
    rng = np.random.default_rng(7)
    s = _series(list(rng.normal(size=400)))
    bands = rolling_quantile_bands(s, window_years=1, min_periods=30)
    assert list(bands.columns) == ["p20", "p50", "p80"]
    last = bands.iloc[-1]
    assert last["p20"] <= last["p50"] <= last["p80"]


def test_zscore() -> None:
    s = _series(list(range(1, 11)))
    value = zscore(s, value=10)
    assert np.isfinite(value)
    assert value > 1
