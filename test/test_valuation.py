"""估值聚合与派生指标测试。"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from indexval.compute.valuation import (
    aggregate_dividend_yield,
    aggregate_pe,
    aggregate_pb,
    aggregate_roe,
    earnings_yield_pct,
    erp,
    implied_earnings,
    ttm_from_cumulative,
)


def test_aggregate_pe_includes_negative_by_default() -> None:
    caps = pd.Series([100.0, 300.0, 100.0], index=["a", "b", "c"])
    profits = pd.Series([10.0, 15.0, -20.0], index=["a", "b", "c"])
    assert aggregate_pe(caps, profits) == pytest.approx(500.0 / 5.0)


def test_aggregate_pe_excludes_negative_when_requested() -> None:
    caps = pd.Series([100.0, 300.0, 100.0], index=["a", "b", "c"])
    profits = pd.Series([10.0, 15.0, -20.0], index=["a", "b", "c"])
    assert aggregate_pe(caps, profits, include_negative=False) == pytest.approx(400.0 / 25.0)


def test_aggregate_pe_nan_when_total_earnings_not_positive() -> None:
    assert math.isnan(aggregate_pe([100, 100], [-10, -5]))
    assert math.isnan(aggregate_pe([], []))


def test_aggregate_pb() -> None:
    assert aggregate_pb([100, 300], [50, 150]) == pytest.approx(2.0)


def test_aggregate_dividend_yield_percent() -> None:
    assert aggregate_dividend_yield([4, 6], [100, 300]) == pytest.approx(2.5)


def test_aggregate_roe_percent() -> None:
    assert aggregate_roe([10, 15], [100, 100]) == pytest.approx(12.5)


def test_ttm_from_cumulative() -> None:
    assert ttm_from_cumulative(100, 30, 20) == pytest.approx(110)
    assert math.isnan(ttm_from_cumulative(100, float("nan"), 20))


def test_earnings_yield_and_erp_modes() -> None:
    assert earnings_yield_pct(16) == pytest.approx(6.25)
    assert erp(6.25, 1.8, mode="difference") == pytest.approx(4.45)
    assert erp(6.25, 1.8, mode="ratio") == pytest.approx(6.25 / 1.8)
    assert math.isnan(erp(6.25, 0, mode="ratio"))
    assert math.isnan(earnings_yield_pct(0))


def test_erp_series_alignment() -> None:
    ey = pd.Series([6.0, 7.0], index=pd.to_datetime(["2026-01-01", "2026-01-02"]))
    bond = pd.Series([2.0, 2.1], index=ey.index)
    result = erp(ey, bond, mode="difference")
    assert result.tolist() == pytest.approx([4.0, 4.9])


def test_implied_earnings() -> None:
    assert implied_earnings(4000, 16) == pytest.approx(250)
    assert math.isnan(implied_earnings(4000, 0))
