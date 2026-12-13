"""行业修正测试。"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from indexval.compute.graham import GrahamParams
from indexval.compute.industry import (
    SectorFairPeParams,
    composition_adjusted_earnings_yield,
    industry_earnings_weights,
    normalize_weights,
    sector_fair_pe,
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


def _sector_metrics() -> pd.DataFrame:
    """内存 Damodaran 行业指标（emerging 口径）。"""
    return pd.DataFrame(
        {
            "universe": ["emerging", "emerging", "emerging"],
            "industry": ["Banks (Regional)", "Software (Internet)", "Semiconductor"],
            "cost_of_equity": [8.0, 13.0, 17.0],
            "growth_pct": [6.0, 10.0, 26.0],
        }
    )


_SECTOR_MAP = {
    "银行": "Banks (Regional)",
    "科技": "Software (Internet)",
    "半导体": "Semiconductor",
}


def test_sector_fair_pe_weighted() -> None:
    weights = {"银行": 40.0, "科技": 60.0}
    result = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging", index_growth_pct=5.0
    )
    # 银行: r=8, g=5 -> 1.05/0.03 = 35.0
    # 科技: r=13, g=5 -> 1.05/0.08 = 13.125
    assert result.fair_pe == pytest.approx(35.0 * 0.4 + 13.125 * 0.6, abs=0.1)
    assert result.coverage == pytest.approx(1.0)
    assert result.effective_coverage == pytest.approx(1.0)
    assert all(row["status"] == "ok" for row in result.rows)


def test_sector_fair_pe_spread_cap() -> None:
    """r 较低时 g 被限制在 r - min_spread，合理 PE 不爆炸。"""
    metrics = pd.DataFrame(
        {
            "universe": ["emerging"],
            "industry": ["Banks (Regional)"],
            "cost_of_equity": [6.0],
            "growth_pct": [4.0],
        }
    )
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights, metrics, _SECTOR_MAP, "emerging", index_growth_pct=4.0
    )
    # r=6, g=4 -> g_eff=min(4, 3.5)=3.5 -> 1.035/0.025 = 41.4
    assert result.fair_pe == pytest.approx(41.4, abs=0.1)


def test_sector_fair_pe_max_pe_cap() -> None:
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights,
        _sector_metrics(),
        _SECTOR_MAP,
        "emerging",
        index_growth_pct=6.0,
        params=SectorFairPeParams(min_spread_pct=0.1, max_fair_pe=30.0),
    )
    # 无上限时应为 1.05/0.03 = 35.0，被截断到 30
    assert result.fair_pe == pytest.approx(30.0)


def test_sector_fair_pe_coverage_fail() -> None:
    weights = {"银行": 50.0, "未知行业": 50.0}
    result = sector_fair_pe(weights, _sector_metrics(), _SECTOR_MAP, "emerging")
    assert result.fair_pe is None
    assert result.coverage == pytest.approx(0.5)
    assert any("覆盖率" in w for w in result.warnings)


def test_sector_fair_pe_effective_coverage_with_total() -> None:
    """total_weight 提供时，覆盖率按指数总权重计算（含无标签成分）。"""
    weights = {"银行": 60.0}
    result = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging", total_weight=100.0
    )
    assert result.effective_coverage == pytest.approx(0.6)
    assert result.fair_pe is None  # 0.6 < 0.8


def test_sector_fair_pe_fallback_growth() -> None:
    metrics = _sector_metrics().drop(columns=["growth_pct"])
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights, metrics, _SECTOR_MAP, "emerging", index_growth_pct=5.0
    )
    # g 回退到指数级 5 -> r=8: min(5, 5.5)=5 -> 1.05/0.03 = 35
    assert result.fair_pe == pytest.approx(35.0, abs=0.1)


def test_sector_fair_pe_multi_mapping_mean() -> None:
    mapping = {"银行": ["Banks (Regional)", "Software (Internet)"]}
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights, _sector_metrics(), mapping, "emerging", index_growth_pct=8.0
    )
    # r = (8+13)/2 = 10.5, g = 8 -> 截断到 5 -> 1.05/0.055 = 19.09
    assert result.fair_pe == pytest.approx(19.09, abs=0.1)


def test_sector_fair_pe_missing_metrics_row() -> None:
    weights = {"银行": 100.0}
    empty_metrics = _sector_metrics().iloc[:0]
    result = sector_fair_pe(weights, empty_metrics, _SECTOR_MAP, "emerging")
    assert result.fair_pe is None
    assert result.rows[0]["status"] == "缺行业数据"


def test_sector_fair_pe_empty_weights_raises() -> None:
    with pytest.raises(ValueError):
        sector_fair_pe({}, _sector_metrics(), _SECTOR_MAP, "emerging")


def test_sector_fair_pe_emerging_uses_index_growth() -> None:
    """新兴市场统一使用指数级 g，不用美国行业增速。"""
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging", index_growth_pct=4.0
    )
    # g=4（指数级），不是 6（美国银行业增速）-> r=8: min(4, 5.5)=4 -> 1.04/0.04 = 26
    assert result.fair_pe == pytest.approx(26.0, abs=0.1)
    # 关闭该选项时使用行业增速 6 -> 1.05/0.03 = 35
    result_us_growth = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging", index_growth_pct=4.0,
        params=SectorFairPeParams(emerging_uses_index_growth=False),
    )
    assert result_us_growth.fair_pe == pytest.approx(35.0, abs=0.1)


def test_sector_fair_pe_growth_clamped() -> None:
    """负增速截断到 0；超高增速截断到 growth_max。"""
    metrics = pd.DataFrame(
        {
            "universe": ["us", "us"],
            "industry": ["Software (Internet)", "Semiconductor"],
            "cost_of_equity": [11.5, 10.7],
            "growth_pct": [-1.5, 26.2],
        }
    )
    weights = {"科技": 100.0}
    # g=0 -> 1/0.115 = 8.7
    result = sector_fair_pe(weights, metrics, {"科技": "Software (Internet)"}, "us")
    assert result.fair_pe == pytest.approx(8.7, abs=0.1)
    result2 = sector_fair_pe(weights, metrics, {"科技": "Semiconductor"}, "us")
    # g=26.2 -> 截断到 5 -> 1.05/0.057 = 18.42
    assert result2.fair_pe == pytest.approx(18.42, abs=0.1)


def test_sector_fair_pe_uses_cn_industry_growth() -> None:
    """新兴市场行业增速用中证一级行业指数增速（经映射），不再全部相同。"""
    weights = {"银行": 50.0, "科技": 50.0}
    growth = {"000992": 3.0, "000993": 8.0}
    growth_map = {"Banks (Regional)": "000992", "Software (Internet)": "000993"}
    result = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging",
        index_growth_pct=2.0, industry_growth=growth, growth_index_map=growth_map,
    )
    by_label = {row["label"]: row for row in result.rows}
    assert by_label["银行"]["growth_pct"] == pytest.approx(3.0)
    assert by_label["科技"]["growth_pct"] == pytest.approx(5.0)  # 8 截断到上限 5


def test_sector_fair_pe_growth_fallback_to_index() -> None:
    """行业增速缺失时回退到指数级 g。"""
    weights = {"银行": 100.0}
    result = sector_fair_pe(
        weights, _sector_metrics(), _SECTOR_MAP, "emerging",
        index_growth_pct=2.0, industry_growth={}, growth_index_map={},
    )
    assert result.rows[0]["growth_pct"] == pytest.approx(2.0)
