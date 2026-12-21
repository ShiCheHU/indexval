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


def test_sector_fair_pe_in_pipeline(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    holdings = pd.DataFrame(
        {
            "stock_code": ["A", "B"],
            "stock_name": ["甲", "乙"],
            "exchange": ["CN", "CN"],
            "weight": [40.0, 60.0],
            "industry": ["银行", "银行"],
        }
    )
    metrics = pd.DataFrame(
        {
            "universe": ["emerging"],
            "industry": ["Banks (Regional)"],
            "cost_of_equity": [8.0],
            "growth_pct": [6.0],
            "updated_at": [pd.Timestamp("2026-01-05")],
        }
    )
    from dataclasses import replace as _replace
    settings_us_growth = _replace(
        settings,
        industry=_replace(
            settings.industry, damodaran_emerging_uses_index_growth=False
        ),
    )
    analysis = analyze_index(
        indices["csi300"], daily, rates, settings_us_growth,
        holdings=holdings, industry_metrics=metrics,
    )
    latest = analysis.latest
    # 银行 r=8 g=6 -> g 截断到 5 -> 1.05/0.03 = 35.0
    assert latest["sector_fair_pe"] == pytest.approx(35.0, abs=0.1)
    assert latest["sector_fair_pe_coverage"] == pytest.approx(1.0)
    assert latest["sector_margin_pct"] is not None
    assert latest["conclusion_basis"] == "sector_fair_pe"
    assert latest["sector_metrics_updated_at"] == pd.Timestamp("2026-01-05").date()
    assert latest["sector_fair_pe_rows"][0]["label"] == "银行"


def test_sector_fair_pe_uses_index_growth_for_emerging(settings, indices) -> None:
    """新兴市场默认统一用指数级 g，而不是美国行业增速。"""
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    holdings = pd.DataFrame(
        {
            "stock_code": ["A"],
            "stock_name": ["甲"],
            "exchange": ["CN"],
            "weight": [100.0],
            "industry": ["银行"],
        }
    )
    metrics = pd.DataFrame(
        {
            "universe": ["emerging"],
            "industry": ["Banks (Regional)"],
            "cost_of_equity": [8.0],
            "growth_pct": [6.0],
        }
    )
    analysis = analyze_index(
        indices["csi300"], daily, rates, settings,
        holdings=holdings, industry_metrics=metrics,
    )
    row = analysis.latest["sector_fair_pe_rows"][0]
    # 行业合理 PE 用的是长窗口（10 年）指数级 g，不是格雷厄姆的 5 年 g
    assert row["growth_pct"] == pytest.approx(
        analysis.latest["growth_pct_sector"]
    )
    assert 0 <= row["growth_pct"] <= 5
    # 用行业增速 6 时应为 35；用指数级 g 时结果不同，验证确实换了 g
    assert row["fair_pe"] != pytest.approx(35.0, abs=0.05)


def test_sector_fair_pe_absent_without_data(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["csi300"], daily, rates, settings)
    assert analysis.latest["sector_fair_pe"] is None
    assert analysis.latest["conclusion_basis"] == "graham"
    assert any("Damodaran" in w for w in analysis.warnings)


def test_sector_fair_pe_coverage_blocks_conclusion(settings, indices) -> None:
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    holdings = pd.DataFrame(
        {
            "stock_code": ["A", "B"],
            "stock_name": ["甲", "乙"],
            "exchange": ["CN", "CN"],
            "weight": [40.0, 60.0],
            "industry": ["银行", "未知行业"],
        }
    )
    metrics = pd.DataFrame(
        {
            "universe": ["emerging"],
            "industry": ["Banks (Regional)"],
            "cost_of_equity": [8.0],
            "growth_pct": [6.0],
        }
    )
    analysis = analyze_index(
        indices["csi300"], daily, rates, settings,
        holdings=holdings, industry_metrics=metrics,
    )
    assert analysis.latest["sector_fair_pe"] is None  # 覆盖率 40% < 80%
    assert analysis.latest["conclusion_basis"] == "graham"


def test_sector_fair_pe_skipped_for_cni_partial_holdings(settings, indices) -> None:
    """国证前十大权重（部分覆盖）不输出行业合理 PE，避免覆盖率虚高。"""
    daily = _synthetic_daily("2010-01-01", "2026-11-30")
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    holdings = pd.DataFrame(
        {
            "stock_code": ["A", "B"],
            "stock_name": ["甲", "乙"],
            "exchange": ["CN", "CN"],
            "weight": [40.0, 60.0],
            "industry": ["工业", "工业"],
            "source": ["cni", "cni"],
        }
    )
    metrics = pd.DataFrame(
        {
            "universe": ["emerging"],
            "industry": ["Machinery"],
            "cost_of_equity": [9.0],
            "growth_pct": [5.0],
        }
    )
    analysis = analyze_index(
        indices["chinext"], daily, rates, settings,
        holdings=holdings, industry_metrics=metrics,
    )
    assert analysis.latest["sector_fair_pe"] is None
    assert analysis.latest["conclusion_basis"] == "graham"
    assert any("前十大" in w for w in analysis.warnings)


def test_conclusion_for_respects_sector_basis(settings) -> None:
    """报告里重复计算结论时，行业合理 PE 覆盖不被格雷厄姆口径回退。"""
    latest = {
        "conclusion_basis": "sector_fair_pe",
        "sector_margin_pct": -7.2,   # -> 合理
        "graham_margin_pct": 38.3,   # 若回退会变成 显著低估
    }
    assert conclusion_for("graham", latest, settings) == "合理"
    latest["conclusion_basis"] = "graham"
    assert conclusion_for("graham", latest, settings) == "显著低估"


def test_bond_analysis(settings, indices) -> None:
    """债券指数：无 PE，估值用 10Y 收益率历史分位。"""
    daily = _synthetic_daily("2015-01-01", "2026-11-30")
    daily = daily.drop(columns=["pe_ttm", "volume", "turnover", "cons_number"])
    rates = pd.DataFrame(
        {
            "date": daily["date"],
            "cn_10y": 2.5 + 0.5 * np.sin(np.linspace(0, 30, len(daily))),
            "us_10y": 4.0,
        }
    )
    analysis = analyze_index(indices["cgb_7_10y"], daily, rates, settings)
    latest = analysis.latest
    assert latest["bond_yield_pct"] is not None
    assert latest["yield_pctl_10y"] is not None
    assert 0 <= latest["yield_pctl_10y"] <= 100
    assert latest["pe_ttm"] is None
    assert latest["conclusion"] in {"低估", "显著低估", "偏低", "合理", "偏高", "高估", "数据不足"}
    assert latest["conclusion_basis"] == "yield_percentile"
    assert latest["vol_window_pct"] is not None
    assert latest["max_drawdown_window_pct"] is not None
    assert "yield_band_p50" in analysis.history.columns
    assert any("收益率历史分位" in w for w in analysis.warnings)


def test_etf_analysis_uses_snapshot(settings, indices) -> None:
    """美股 ETF：估值来自发行商快照，风险/情绪来自日线，结论为数据不足。"""
    daily = _synthetic_daily("2016-12-19", "2026-11-30")
    daily = daily.drop(columns=["pe_ttm", "turnover", "cons_number"])
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    snapshot = {
        "ticker": "SCHD",
        "pe": 18.21,
        "pb": 3.91,
        "dividend_yield_pct": 2.98,
        "sec_yield_pct": 3.30,
        "eps_growth_pct": None,
        "expense_pct": 0.06,
        "roe_pct": 33.74,
        "as_of": pd.Timestamp("2026-11-30").date(),
        "source": "schwab",
    }
    analysis = analyze_index(
        indices["schd"], daily, rates, settings, etf_snapshot=snapshot
    )
    latest = analysis.latest
    assert latest["pe_ttm"] == pytest.approx(18.21)
    assert latest["pb"] == pytest.approx(3.91)
    assert latest["dy_pct"] == pytest.approx(2.98)
    assert latest["sec_yield_pct"] == pytest.approx(3.30)
    assert latest["roe_pct"] == pytest.approx(33.74)
    assert latest["snapshot_source"] == "schwab"
    assert latest["conclusion"] == "数据不足"
    assert latest["conclusion_basis"] == "etf_snapshot"
    assert latest["vol_window_pct"] is not None
    assert latest["market_heat"] is not None
    assert latest["panic_score"] is not None
    assert any("当前估值快照" in w for w in analysis.warnings)
    assert "drawdown" in analysis.history.columns


def test_etf_analysis_without_snapshot(settings, indices) -> None:
    daily = _synthetic_daily("2016-12-19", "2026-11-30")
    daily = daily.drop(columns=["pe_ttm", "turnover", "cons_number"])
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["spyd"], daily, rates, settings)
    assert analysis.latest["pe_ttm"] is None
    assert any("未获取到 ETF 估值快照" in w for w in analysis.warnings)


def test_etf_analysis_dividend_yield_percentile(settings, indices) -> None:
    """ETF 用自算 TTM 股息率历史做分位，并据此给出结论。"""
    daily = _synthetic_daily("2016-12-19", "2026-11-30")
    daily = daily.drop(columns=["pe_ttm", "turnover", "cons_number"])
    # 让价格有波动，股息率分位才不会退化
    daily["close"] = 50.0 + 10.0 * np.sin(np.linspace(0, 30, len(daily)))
    rates = pd.DataFrame({"date": daily["date"], "cn_10y": 2.5, "us_10y": 4.0})
    div_dates = [
        pd.Timestamp("2016-12-21") + pd.DateOffset(months=3 * i) for i in range(40)
    ]
    dividends = pd.DataFrame({"date": div_dates, "amount": [0.5] * len(div_dates)})
    snapshot = {
        "ticker": "SCHD",
        "pe": 18.21,
        "pb": 3.91,
        "dividend_yield_pct": 2.98,
        "sec_yield_pct": 3.30,
        "eps_growth_pct": None,
        "expense_pct": 0.06,
        "roe_pct": 33.74,
        "as_of": pd.Timestamp("2026-11-30").date(),
        "source": "schwab",
    }
    analysis = analyze_index(
        indices["schd"], daily, rates, settings,
        etf_snapshot=snapshot, etf_dividends=dividends,
    )
    latest = analysis.latest
    assert latest["dy_computed_pct"] is not None
    assert latest["dy_pctl_10y"] is not None
    assert 0 <= latest["dy_pctl_10y"] <= 100
    assert latest["conclusion_basis"] == "etf_dividend_yield_percentile"
    assert latest["conclusion"] in {"低估", "显著低估", "偏低", "合理", "偏高", "高估"}
    assert "dy_band_p50" in analysis.history.columns
    assert analysis.history["dividend_yield_pct"].notna().any()
    assert any("股息率历史分位" in w for w in analysis.warnings)
