"""格雷厄姆公式测试。"""

from __future__ import annotations

import math

import pytest

from indexval.compute.graham import (
    GrahamParams,
    graham_fair_pe,
    graham_number,
    graham_number_breadth,
    graham_safety_margin,
    sector_weighted_fair_pe,
)


def test_fair_pe_formula() -> None:
    # (8.5 + 2*5) * 4.4 / 7.6
    expected = (8.5 + 10) * 4.4 / 7.6
    assert graham_fair_pe(5, 7.6) == pytest.approx(expected)


def test_growth_is_clamped() -> None:
    params = GrahamParams(growth_min_pct=0, growth_max_pct=15)
    expected = (8.5 + 30) * 4.4 / 7.6
    assert graham_fair_pe(100, 7.6, params) == pytest.approx(expected)
    assert graham_fair_pe(-5, 7.6, params) == pytest.approx(8.5 * 4.4 / 7.6)


def test_invalid_bond_yield_returns_nan() -> None:
    assert math.isnan(graham_fair_pe(5, 0))
    assert math.isnan(graham_fair_pe(5, -1))


def test_safety_margin() -> None:
    assert graham_safety_margin(10, 12) == pytest.approx(10 / 12 - 1)
    assert math.isnan(graham_safety_margin(10, 0))


def test_graham_number() -> None:
    assert graham_number(5, 20) == pytest.approx(math.sqrt(22.5 * 5 * 20))
    assert math.isnan(graham_number(-1, 20))


def test_sector_weighted_fair_pe_uses_earnings_weights() -> None:
    weights = {"a": 0.5, "b": 0.5}
    fairs = {"a": 10.0, "b": 20.0}
    assert sector_weighted_fair_pe(weights, fairs) == pytest.approx(15.0)


def test_graham_number_breadth() -> None:
    prices = {"a": 10, "b": 20}
    grahams = {"a": 15, "b": 15}
    caps = {"a": 100, "b": 100}
    assert graham_number_breadth(prices, grahams, caps) == pytest.approx(50.0)


def test_bond_yield_floor_and_fair_pe_cap() -> None:
    params = GrahamParams(min_bond_yield_pct=3.0, max_fair_pe=60.0)
    # Y 被抬到 3%，合理 PE = (8.5 + 30) * 4.4 / 3
    assert graham_fair_pe(15, 1.0, params) == pytest.approx((8.5 + 30) * 4.4 / 3)
    # 不设 Y 下限时，极端低利率会被合理 PE 上限截断
    cap_only = GrahamParams(min_bond_yield_pct=0.0, max_fair_pe=60.0)
    assert graham_fair_pe(15, 0.5, cap_only) == pytest.approx(60.0)
