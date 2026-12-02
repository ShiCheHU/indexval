"""行业修正测试。"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from indexval.compute.graham import GrahamParams
from indexval.compute.industry import (
    composition_adjusted_earnings_yield,
    industry_earnings_weights,
    normalize_weights,
    sector_graham_fair_pe,
    sector_neutral_percentile,
    weighted_average,
)


def test_normalize_weights() -> None:
    result = normalize_weights({"a": 2, "b": 2})
    assert result.tolist() == pytest.approx([0.5, 0.5])


def test_weighted_average_coverage() -> None:
    values = pd.Series({"a": 60.0})
    weights = pd.Series({"a": 0.5, "b": 0.5})
    assert math.isnan(weighted_average(values, weights, min_coverage=0.8))
    assert weighted_average(values, weights, min_coverage=0.4) == pytest.approx(60)


def test_sector_neutral_percentile() -> None:
    percentiles = pd.Series({"a": 60.0, "b": 40.0})
    weights = pd.Series({"a": 0.5, "b": 0.5})
    assert sector_neutral_percentile(percentiles, weights) == pytest.approx(50)


def test_composition_adjusted_earnings_yield() -> None:
    dates = pd.to_datetime(["2026-01-01", "2026-01-02"])
    sector_ep = pd.DataFrame({"a": [10.0, 10.0], "b": [20.0, None]}, index=dates)
    weights = pd.Series({"a": 0.5, "b": 0.5})
    result = composition_adjusted_earnings_yield(sector_ep, weights, min_coverage=0.8)
    assert result.iloc[0] == pytest.approx(15.0)
    assert math.isnan(result.iloc[1])


def test_industry_earnings_weights() -> None:
    result = industry_earnings_weights({"a": 100, "b": 300})
    assert result["a"] == pytest.approx(0.25)
    assert result["b"] == pytest.approx(0.75)


def test_sector_graham_fair_pe() -> None:
    params = GrahamParams()
    earnings_weights = pd.Series({"a": 0.5, "b": 0.5})
    growth = pd.Series({"a": 0.0, "b": 10.0})
    result = sector_graham_fair_pe(earnings_weights, growth, bond_yield_pct=7.6, params=params)
    expected_a = 8.5 * 4.4 / 7.6
    expected_b = (8.5 + 20) * 4.4 / 7.6
    assert result == pytest.approx((expected_a + expected_b) / 2)
