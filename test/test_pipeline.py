"""单指数分析流水线测试（合成数据，不访问网络）。"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from indexval.compute.pipeline import analyze_index, conclusion_for
from indexval.config import load_indices, load_settings


def _synthetic_daily(start: str, end: str) -> pd.DataFrame:
    dates = pd.bdate_range(start, end)
    n = len(dates)
    close = 3000.0 * np.exp(np.linspace(0.0, 0.55, n))
    pe = 13.0 + 2.0 * np.sin(np.linspace(0.0, 40.0, n))
    volume = 1e8 * (1.0 + 0.2 * np.sin(np.linspace(0.0, 25.0, n)))
    return pd.DataFrame(
        {
            "date": dates,
            "close": close,
            "pe_ttm": pe,
            "volume": volume,
            "turnover": volume * close,
            "cons_number": 300,
        }
    )


@pytest.fixture(scope="module")
def settings():
    return load_settings()


@pytest.fixture(scope="module")
def indices():
    return {item.id: item for item in load_indices()}


def test_analyze_index_csi300(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame(
        {
            "date": daily["date"],
            "cn_10y": 2.5,
            "us_10y": 4.0,
        }
    )
    official = {
        "date": daily["date"].iloc[-1],
        "pe1": float(daily["pe_ttm"].iloc[-1]),
        "pe2": float(daily["pe_ttm"].iloc[-1]) * 1.1,
        "dy1": 3.2,
        "dy2": 2.9,
    }
    analysis = analyze_index(indices["csi300"], daily, rates, settings, official)

    latest = analysis.latest
    assert latest["pe_ttm"] == pytest.approx(float(daily["pe_ttm"].iloc[-1]))
    assert 0 <= latest["pe_pctl_10y"] <= 100
    assert 0 <= latest["temperature"] <= 100
    assert latest["dy_pct"] == pytest.approx(3.2)
    assert latest["risk_window_years"] == 1
    assert latest["vol_window_pct"] is not None
    assert latest["max_drawdown_window_pct"] is not None
    assert latest["market_heat"] is not None
    assert 1 <= latest["market_heat"] <= 100
    assert latest["market_heat_components"]
    assert latest["panic_score"] is not None
    assert 1 <= latest["panic_score"] <= 100
    assert latest["panic_components"]
    assert latest["sentiment_basis"] in {"成交额", "成交量"}
    assert latest["conclusion"] in {"低估", "显著低估", "偏低", "合理", "偏高", "高估", "数据不足"}
    assert set(analysis.components).issubset(
        {"pe_percentile", "erp_percentile", "graham_margin_percentile"}
    )
    # 温度方向：0–100 越高越贵。PE 分位直接用；ERP/安全边际分位需反向。
    if latest.get("pe_pctl_10y") is not None:
        assert analysis.components["pe_percentile"] == pytest.approx(latest["pe_pctl_10y"])
    if latest.get("erp_pctl_10y") is not None:
        assert analysis.components["erp_percentile"] == pytest.approx(
            100.0 - latest["erp_pctl_10y"]
        )
    if latest.get("graham_margin_pctl_10y") is not None:
        assert analysis.components["graham_margin_percentile"] == pytest.approx(
            100.0 - latest["graham_margin_pctl_10y"]
        )
    for column in ["pe_band_p20", "pe_band_p50", "pe_band_p80", "erp_band_p20", "drawdown"]:
        assert column in analysis.history.columns
    assert not analysis.history.empty


def test_short_history_warning(settings, indices) -> None:
    daily = _synthetic_daily("2024-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["csi_a50"], daily, rates, settings)
    assert any("历史仅" in warning for warning in analysis.warnings)


def test_total_return_dividend_yield(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    dates = daily["date"]
    n = len(dates)
    # 全收益 = 价格 × 每年 5% 的累计股息收益 => 12 个月股息率约 5%
    tr = pd.DataFrame(
        {
            "date": dates,
            "close": daily["close"].to_numpy() * (1.05 ** (np.arange(n) / 252.0)),
        }
    )
    rates = pd.DataFrame({"date": dates, "cn_10y": 2.5, "us_10y": 4.0})
    official = {"date": dates.iloc[-1], "pe1": 13.0, "pe2": 14.0, "dy1": 4.0, "dy2": 3.8}
    analysis = analyze_index(
        indices["csi300"], daily, rates, settings, official, total_return=tr
    )
    latest = analysis.latest
    assert latest["dy_computed_pct"] == pytest.approx(5.0, abs=0.15)
    assert latest["dy_computed_display_pct"] == pytest.approx(4.0, abs=0.12)
    assert latest["dy_pctl_10y"] is not None
    assert "dividend_yield_percentile" in analysis.components
    assert "dy_band_p50" in analysis.history.columns


def test_empty_daily_raises(settings, indices) -> None:
    with pytest.raises(ValueError):
        analyze_index(indices["csi300"], pd.DataFrame(), pd.DataFrame(), settings)


def test_conclusion_methods(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["csi300"], daily, rates, settings)
    for method in ["graham", "pe_percentile", "erp", "composite"]:
        label = conclusion_for(method, analysis.latest, settings)
        assert label in {"低估", "显著低估", "偏低", "合理", "偏高", "高估", "数据不足"}


def test_pb_and_roe_percentiles(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    daily["pb"] = 1.5 + 0.3 * np.sin(np.linspace(0.0, 30.0, len(daily)))
    daily["roe"] = 10.0 + 2.0 * np.cos(np.linspace(0.0, 20.0, len(daily)))
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["csi300"], daily, rates, settings)
    latest = analysis.latest
    assert latest["pb"] is not None
    assert latest["roe_pct"] is not None
    assert latest["pb_pctl_10y"] is not None
    assert "pb_percentile" in analysis.components
    assert analysis.components["pb_percentile"] == pytest.approx(
        100.0 - latest["pb_pctl_10y"]
    )


def test_rate_missing_on_latest_date_uses_previous(settings, indices) -> None:
    daily = _synthetic_daily("2025-01-01", "2026-12-01")
    rates = pd.DataFrame(
        {
            "date": daily["date"],
            "cn_10y": [2.5] * (len(daily) - 1) + [float("nan")],
            "us_10y": [4.0] * len(daily),
        }
    )
    analysis = analyze_index(indices["csi300"], daily, rates, settings)
    assert analysis.latest["date"] == pd.Timestamp("2026-12-01")
    assert analysis.latest["bond_yield_pct"] == pytest.approx(2.5)
    assert analysis.latest["erp"] is not None
