"""HTML 报告生成测试。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from indexval.compute.pipeline import analyze_index
from indexval.config import load_indices, load_settings
from indexval.viz.report import build_report


def _analysis():
    settings = load_settings()
    indices = {item.id: item for item in load_indices()}
    dates = pd.bdate_range("2010-01-01", "2026-11-30")
    n = len(dates)
    daily = pd.DataFrame(
        {
            "date": dates,
            "close": 3000.0 * np.exp(np.linspace(0, 0.5, n)),
            "pe_ttm": 13.0 + 2.0 * np.sin(np.linspace(0, 40, n)),
            "cons_number": 300,
        }
    )
    rates = pd.DataFrame({"date": dates, "cn_10y": 2.5, "us_10y": 4.0})
    official = {"date": dates[-1], "pe1": 13.0, "pe2": 14.0, "dy1": 3.1, "dy2": 2.8}
    analysis = analyze_index(indices["csi300"], daily, rates, settings, official)
    return settings, analysis


def test_build_report(tmp_path) -> None:
    settings, analysis = _analysis()
    # 测试时关闭内联 plotly.js，避免生成 8MB 文件
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([analysis], settings, output_dir=tmp_path, method="graham")
    summary = paths["summary"]
    detail = paths["details"]["csi300"]
    assert summary.exists() and detail.exists()
    summary_text = summary.read_text(encoding="utf-8")
    detail_text = detail.read_text(encoding="utf-8")
    assert "沪深300" in summary_text
    assert "summary-table" in summary_text
    assert "格雷厄姆" in summary_text
    assert "市场温度" in summary_text
    assert "恐慌度" in summary_text
    assert "PE/收益率分位" in summary_text
    assert "PB分位" in summary_text
    assert "class=\"badge\"" not in summary_text
    assert "沪深300" in detail_text
    assert "plotly" in detail_text.lower()
    assert "PE-TTM" in detail_text
    assert 'id="range-start"' in detail_text
    assert "持仓权重" in detail_text


def test_build_report_empty(tmp_path) -> None:
    settings = load_settings()
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([], settings, output_dir=tmp_path)
    assert paths["summary"].exists()
    assert paths["details"] == {}


def test_build_report_sector_fair_pe_and_factset(tmp_path) -> None:
    settings = load_settings()
    indices = {item.id: item for item in load_indices()}
    dates = pd.bdate_range("2010-01-01", "2026-11-30")
    n = len(dates)
    daily = pd.DataFrame(
        {
            "date": dates,
            "close": 3000.0 * np.exp(np.linspace(0, 0.5, n)),
            "pe_ttm": 13.0 + 2.0 * np.sin(np.linspace(0, 40, n)),
            "cons_number": 300,
        }
    )
    rates = pd.DataFrame({"date": dates, "cn_10y": 2.5, "us_10y": 4.0})
    official = {"date": dates[-1], "pe1": 13.0, "pe2": 14.0, "dy1": 3.1, "dy2": 2.8}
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
    analysis = analyze_index(
        indices["csi300"], daily, rates, settings, official,
        holdings=holdings, industry_metrics=metrics,
    )
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([analysis], settings, output_dir=tmp_path, method="graham")
    detail = paths["details"]["csi300"].read_text(encoding="utf-8")
    assert "行业合理PE" in detail
    assert "行业占比" in detail
    assert "合理PE" in detail
    # 沪深300 详情页不应出现 FactSet 周报块
    assert "FactSet Earnings Insight" not in detail


def test_build_report_factset_block_sp500_only(tmp_path) -> None:
    settings = load_settings()
    indices = {item.id: item for item in load_indices()}
    dates = pd.bdate_range("2010-01-01", "2026-11-30")
    n = len(dates)
    daily = pd.DataFrame(
        {
            "date": dates,
            "close": 3000.0 * np.exp(np.linspace(0, 0.5, n)),
            "pe_ttm": 20.0 + 2.0 * np.sin(np.linspace(0, 40, n)),
            "cons_number": 300,
        }
    )
    rates = pd.DataFrame({"date": dates, "cn_10y": 2.5, "us_10y": 4.0})
    analysis = analyze_index(indices["sp500"], daily, rates, settings)
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    external_refs = {
        "sp500_forward_pe": {
            "source": "factset", "name": "sp500_forward_pe",
            "label": "标普500 未来12个月PE", "value": 17.5,
            "as_of": pd.Timestamp("2026-12-04").date(),
        },
        "sp500_trailing_pe": {
            "source": "factset", "name": "sp500_trailing_pe",
            "label": "标普500 过去12个月PE", "value": 23.7,
            "as_of": pd.Timestamp("2026-12-04").date(),
        },
    }
    paths = build_report(
        [analysis], settings, output_dir=tmp_path, method="graham",
        external_refs=external_refs,
    )
    detail = paths["details"]["sp500"].read_text(encoding="utf-8")
    assert "外部参考" in detail
    assert "17.5" in detail
    assert "23.7" in detail


def test_build_report_bond(tmp_path) -> None:
    """债券指数：汇总表显示收益率/收益率分位，详情页走债券口径。"""
    settings = load_settings()
    indices = {item.id: item for item in load_indices()}
    dates = pd.bdate_range("2015-01-01", "2026-11-30")
    n = len(dates)
    daily = pd.DataFrame(
        {
            "date": dates,
            "close": 120.0 + 20.0 * np.sin(np.linspace(0, 8, n)),
        }
    )
    rates = pd.DataFrame(
        {
            "date": dates,
            "cn_10y": 2.5 + 0.5 * np.sin(np.linspace(0, 30, n)),
            "us_10y": 4.0,
        }
    )
    analysis = analyze_index(indices["cgb_7_10y"], daily, rates, settings)
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([analysis], settings, output_dir=tmp_path, method="graham")
    summary = paths["summary"].read_text(encoding="utf-8")
    detail = paths["details"]["cgb_7_10y"].read_text(encoding="utf-8")
    assert "股息/收益率" in summary
    assert "PE/收益率分位" in summary
    assert "国债及政金债7-10年" in summary
    assert "收益率10Y分位" in detail
    assert "估值口径" in detail
    assert "债券指数没有 PE/PB" in detail


def test_perf_figure_rebased_to_window_start() -> None:
    from indexval.viz.report import _build_perf_figure

    settings = load_settings()
    dates = pd.bdate_range("2020-01-01", "2026-11-30")
    closes = np.linspace(100.0, 200.0, len(dates))
    history = pd.DataFrame({"date": dates, "close": closes})
    fig = _build_perf_figure(history, settings)
    y = np.asarray(fig.data[0].y)
    assert y[0] == pytest.approx(0.0)
    assert y[-1] == pytest.approx((closes[-1] / closes[0] - 1) * 100, abs=0.01)
    assert "业绩走势" in fig.layout.title.text
    # customdata 保存原始收盘价，供前端切换区间时重算基准
    assert list(fig.data[0].customdata) == pytest.approx(closes.tolist())


def test_detail_contains_perf_chart_and_rebase_js(tmp_path) -> None:
    settings, analysis = _analysis()
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([analysis], settings, output_dir=tmp_path, method="graham")
    detail = paths["details"]["csi300"].read_text(encoding="utf-8")
    assert 'id="chart-perf"' in detail
    assert "chart-perf" in detail
    assert "yaxis.range" in detail


def test_build_report_etf(tmp_path) -> None:
    """ETF：汇总行显示快照 PE/PB，详情页有业绩走势与估值快照。"""
    settings = load_settings()
    indices = {item.id: item for item in load_indices()}
    dates = pd.bdate_range("2016-12-19", "2026-11-30")
    n = len(dates)
    daily = pd.DataFrame(
        {
            "date": dates,
            "close": 50.0 * np.exp(np.linspace(0, 0.6, n)),
            "volume": 1e6 * (1 + 0.2 * np.sin(np.linspace(0, 25, n))),
        }
    )
    rates = pd.DataFrame({"date": dates, "cn_10y": 2.5, "us_10y": 4.0})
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
    settings = replace(
        settings,
        report=replace(settings.report, include_plotly_inline=False),
    )
    paths = build_report([analysis], settings, output_dir=tmp_path, method="graham")
    summary = paths["summary"].read_text(encoding="utf-8")
    detail = paths["details"]["schd"].read_text(encoding="utf-8")
    assert "SCHD 红利质量" in summary
    assert "18.21" in summary
    assert "3.91" in summary
    assert "ETF 行" in summary
    assert "估值快照" in detail
    assert "18.21" in detail
    assert "Schwab" in detail
    assert 'id="chart-perf"' in detail
    assert "业绩走势" in detail
