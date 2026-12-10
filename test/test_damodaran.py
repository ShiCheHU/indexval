"""Damodaran 适配器测试（内存合成数据，不访问网络）。"""

from __future__ import annotations

import pandas as pd
import pytest

from indexval.adapters.base import DataSourceError
from indexval.adapters.damodaran import (
    parse_growth_sheet,
    parse_nasdaq_summary,
    parse_wacc_sheet,
)


def _wacc_sheet() -> pd.DataFrame:
    """模拟 wacc.xls 的 Industry Averages 表（无表头读取）。"""
    return pd.DataFrame(
        [
            ["Date updated:", pd.Timestamp("2026-01-05"), None],
            ["Created by:", "Aswath Damodaran", None],
            ["Industry Name", "Number of Firms", "Beta", "Cost of Equity", "Cost of Capital"],
            ["Banks (Regional)", 100, 0.6, 0.0795, 0.05],
            ["Software (Internet)", 50, 1.4, 0.1334, 0.12],
            ["Total Market", 500, 1.0, 0.08, 0.07],
        ]
    )


def test_parse_wacc_sheet() -> None:
    frame = parse_wacc_sheet(_wacc_sheet(), universe="emerging")
    assert frame["universe"].tolist() == ["emerging", "emerging"]
    assert frame["industry"].tolist() == ["Banks (Regional)", "Software (Internet)"]
    assert frame["cost_of_equity"].tolist() == pytest.approx([7.95, 13.34])
    assert frame["n_firms"].tolist() == pytest.approx([100, 50])
    assert frame["updated_at"].dt.date.tolist() == [pd.Timestamp("2026-01-05").date()] * 2


def test_parse_wacc_sheet_missing_header() -> None:
    with pytest.raises(DataSourceError):
        parse_wacc_sheet(pd.DataFrame([["x", "y"]]), universe="us")


def test_parse_growth_sheet() -> None:
    raw = pd.DataFrame(
        [
            ["Industry Name", "Number of Firms", "ROE", "Retention Ratio", "Fundamental Growth "],
            ["Banks (Regional)", 100, 0.1, 0.6, 0.06],
            ["Semiconductor", 66, 0.3, 0.9, 0.27],
        ]
    )
    frame = parse_growth_sheet(raw)
    assert frame["industry"].tolist() == ["Banks (Regional)", "Semiconductor"]
    assert frame["growth_pct"].tolist() == pytest.approx([6.0, 27.0])


def test_parse_growth_sheet_positional_fallback() -> None:
    """表头没有 Fundamental Growth 字样时回退到第 5 列。"""
    raw = pd.DataFrame(
        [
            ["Industry Name", "Number of Firms", "ROE", "Retention Ratio", "Growth"],
            ["Banks (Regional)", 100, 0.1, 0.6, 0.06],
        ]
    )
    frame = parse_growth_sheet(raw)
    assert frame["growth_pct"].tolist() == pytest.approx([6.0])


def test_parse_nasdaq_summary() -> None:
    payload = {
        "data": {
            "symbol": "AAPL",
            "summaryData": {
                "Sector": {"label": "Sector", "value": "Technology"},
                "Industry": {"label": "Industry", "value": "Computer Manufacturing"},
            },
        }
    }
    result = parse_nasdaq_summary(payload)
    assert result == {
        "ticker": "AAPL",
        "sector": "Technology",
        "industry": "Computer Manufacturing",
    }


def test_parse_nasdaq_summary_empty() -> None:
    payload = {"data": {"symbol": "ABC", "summaryData": {}}}
    result = parse_nasdaq_summary(payload)
    assert result == {"ticker": "ABC", "sector": "", "industry": ""}


def test_parse_nasdaq_summary_invalid() -> None:
    with pytest.raises(DataSourceError):
        parse_nasdaq_summary({"message": "no data"})
