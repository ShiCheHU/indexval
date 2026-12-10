"""FactSet Earnings Insight 解析测试（合成文本，不访问网络）。"""

from __future__ import annotations

from datetime import date

import pytest

from indexval.adapters.factset import (
    candidate_urls,
    factset_db_rows,
    parse_earnings_insight,
)

TEXT = """
EARNINGS INSIGHT
December 4, 2026
Key Metrics
Valuation: The forward 12-month P/E ratio for the S&P 500 is 17.5. This P/E ratio
is below the 5-year average (19.7) and below the 10-year average (19.1).
The trailing 12-month P/E ratio is 23.7, which is below the 5-year average of 24.4
but equal to the 10-year average of 23.7.
For CY 2027, analysts are projecting earnings growth of 16.5% and revenue growth of 10.0%.
For CY 2026, analysts are projecting earnings growth of 34.4% and revenue growth of 13.7%.
The bottom-up EPS estimate for the S&P 500 (which reflects an aggregation of the
median EPS estimates for CY 2027 for all of the companies in the index) is $427.70.
"""


def test_parse_earnings_insight() -> None:
    result = parse_earnings_insight(TEXT)
    assert result["report_date"] == date(2026, 12, 4)
    assert result["forward_pe"] == pytest.approx(17.5)
    assert result["forward_pe_5y_avg"] == pytest.approx(19.7)
    assert result["forward_pe_10y_avg"] == pytest.approx(19.1)
    assert result["trailing_pe"] == pytest.approx(23.7)
    assert result["trailing_pe_5y_avg"] == pytest.approx(24.4)
    assert result["trailing_pe_10y_avg"] == pytest.approx(23.7)
    assert result["cy_growth"]["CY2026"]["earnings_growth"] == pytest.approx(34.4)
    assert result["cy_growth"]["CY2026"]["revenue_growth"] == pytest.approx(13.7)
    assert result["cy_growth"]["CY2027"]["earnings_growth"] == pytest.approx(16.5)
    assert result["cy_growth"]["CY2027"]["revenue_growth"] == pytest.approx(10.0)
    assert result["bottom_up_eps_next_cy"] == pytest.approx(427.7)


def test_parse_earnings_insight_partial() -> None:
    """句式变化（如年度均值缺席）时其余字段仍可用，且不抛错。"""
    result = parse_earnings_insight("The forward 12-month P/E ratio for the S&P 500 is 17.5. Nothing else.")
    assert result["forward_pe"] == pytest.approx(17.5)
    assert result["forward_pe_5y_avg"] is None
    assert result["trailing_pe"] is None
    assert result["report_date"] is None


def test_parse_earnings_insight_filename_date() -> None:
    result = parse_earnings_insight("no date here", filename="EarningsInsight_120426.pdf")
    assert result["report_date"] == date(2026, 12, 4)


def test_candidate_urls() -> None:
    urls = candidate_urls(date(2026, 12, 10), weeks_back=3)
    assert len(urls) == 3
    assert urls[0].endswith("EarningsInsight_120426.pdf")
    assert urls[1].endswith("EarningsInsight_112726.pdf")
    assert urls[2].endswith("EarningsInsight_112026.pdf")


def test_factset_db_rows() -> None:
    result = parse_earnings_insight(TEXT)
    rows = {row["name"]: row for row in factset_db_rows(result)}
    assert rows["sp500_forward_pe"]["value"] == pytest.approx(17.5)
    assert rows["sp500_forward_pe"]["as_of"] == date(2026, 12, 4)
    assert rows["sp500_bottom_up_eps_next_cy"]["value"] == pytest.approx(427.7)
    assert "sp500_earnings_growth_CY2027" in rows
    assert all(row["source"] == "factset" for row in rows.values())
