"""HTML 报告生成测试。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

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
    assert "PE分位" in summary_text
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
