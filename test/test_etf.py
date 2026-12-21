"""美股红利 ETF 估值快照解析与存储测试（合成数据，不访问网络）。"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from indexval.adapters.base import DataSourceError
from indexval.adapters.etf import (
    parse_ishares_page,
    parse_robinhood_page,
    parse_schwab_page,
    parse_ssga_page,
)
from indexval.store import db


SSGA_HTML = """
<section data-fundComponent="true" id="fund-characteristics">
  <h2 class="comp-title"> Fund Characteristics <span class="date">as of Dec 17 2026</span> </h2>
  <table>
    <tr><th class="label" scope="row"> Price/Earnings
        <span class="info" tabindex="0"><p>desc</p></span></th>
        <td class="data">15.94</td></tr>
    <tr><th class="label" scope="row"> Price/Book Ratio
        <span class="info"><p>desc</p></span></th><td class="data">1.88</td></tr>
    <tr><th class="label" scope="row"> Est. 3-5 Year EPS Growth
        <span class="info"><p>desc</p></span></th><td class="data">9.27%</td></tr>
    <tr><th class="label" scope="row"> Fund Distribution Yield
        <span class="info"><p>desc</p></span></th><td class="data">4.38%</td></tr>
    <tr><th class="label" scope="row"> 30 Day SEC Yield
        <span class="info"><p>desc</p></span></th><td class="data">4.53%</td></tr>
    <tr><th class="label" scope="row"> Gross Expense Ratio
        <span class="info"><p>desc</p></span></th><td class="data">0.07%</td></tr>
  </table>
</section>
"""

SCHWAB_HTML = """
<table>
  <tr class="even"><th scope="row" class="sfm-th__row"><strong><span>Price to Earnings Ratio</span></strong>
      <div class="sfp-subtitle--small">As of 11/30/2026</div></th>
      <td class="hidden">11/30/2026</td><td>18.21</td></tr>
  <tr class="odd"><th scope="row" class="sfm-th__row"><strong><span>Return on Equity</span></strong>
      <div class="sfp-subtitle--small">As of 11/30/2026</div></th>
      <td class="hidden">11/30/2026</td><td>33.74%</td></tr>
  <tr class="odd"><th scope="row" class="sfm-th__row"><strong><span>Price to Book Ratio</span></strong>
      <div class="sfp-subtitle--small">As of 11/30/2026</div></th>
      <td class="hidden">11/30/2026</td><td>3.91</td></tr>
  <tr class="even"><th scope="row" class="sfm-th__row"><strong><span>Distribution Yield (TTM)</span></strong>
      <div class="sfp-subtitle--small">As of 11/30/2026</div></th>
      <td class="hidden">11/30/2026</td><td>2.98%</td></tr>
  <tr class="odd"><th scope="row" class="sfm-th__row"><strong><span>SEC Yield (30 Day)</span></strong>
      <div class="sfp-subtitle--small">As of 12/17/2026</div></th>
      <td class="hidden">12/17/2026</td><td>3.30%</td></tr>
  <tr class="even"><th scope="row" class="sfm-th__row"><strong><span>Total Expense Ratio</span></strong></th>
      <td></td><td>0.060%</td></tr>
</table>
"""

ISHARES_HTML = (
    '&quot;priceEarnings&quot;:{&quot;name&quot;:&quot;priceEarnings&quot;,'
    '&quot;formattedAsOfDate&quot;:&quot;Dec 17, 2026&quot;,'
    '&quot;formattedValue&quot;:&quot;15.04&quot;,&quot;label&quot;:&quot;P/E Ratio&quot;}'
    '&quot;priceBook&quot;:{&quot;formattedAsOfDate&quot;:&quot;Dec 17, 2026&quot;,'
    '&quot;formattedValue&quot;:&quot;1.70&quot;,&quot;label&quot;:&quot;P/B Ratio&quot;}'
    '{"@type":"PropertyValue","name":"30 Day SEC Yield as of","value":"3.42%"}'
    '{"@type":"PropertyValue","name":"12m Trailing Yield as of","value":"3.32%"}'
    '{"@type":"PropertyValue","name":"Expense Ratio:","value":"0.38"}'
)

ROBINHOOD_HTML = (
    "<p>The current ProShares ... ETF(NOBL) stock price is $58.29, with a market "
    "capitalization of 12.01B. The stock trades at a price-to-earnings (P/E) ratio "
    "of 19.41 and offers a dividend yield of 2.44%.</p>"
    "<p>On 2026-12-20, ProShares ... stock traded between a low of $57.87 and a high of $58.80.</p>"
)


def test_parse_ssga_page() -> None:
    result = parse_ssga_page(SSGA_HTML)
    assert result["pe"] == pytest.approx(15.94)
    assert result["pb"] == pytest.approx(1.88)
    assert result["dividend_yield_pct"] == pytest.approx(4.38)
    assert result["sec_yield_pct"] == pytest.approx(4.53)
    assert result["eps_growth_pct"] == pytest.approx(9.27)
    assert result["expense_pct"] == pytest.approx(0.07)
    assert result["as_of"] == date(2026, 12, 17)
    assert result["source"] == "ssga"


def test_parse_schwab_page() -> None:
    result = parse_schwab_page(SCHWAB_HTML)
    assert result["pe"] == pytest.approx(18.21)
    assert result["pb"] == pytest.approx(3.91)
    assert result["roe_pct"] == pytest.approx(33.74)
    assert result["dividend_yield_pct"] == pytest.approx(2.98)
    assert result["sec_yield_pct"] == pytest.approx(3.30)
    assert result["expense_pct"] == pytest.approx(0.06)
    assert result["as_of"] == date(2026, 11, 30)
    assert result["source"] == "schwab"


def test_parse_ishares_page() -> None:
    result = parse_ishares_page(ISHARES_HTML)
    assert result["pe"] == pytest.approx(15.04)
    assert result["pb"] == pytest.approx(1.70)
    assert result["dividend_yield_pct"] == pytest.approx(3.32)
    assert result["sec_yield_pct"] == pytest.approx(3.42)
    assert result["expense_pct"] == pytest.approx(0.38)
    assert result["as_of"] == date(2026, 12, 17)
    assert result["source"] == "ishares"


def test_parse_robinhood_page() -> None:
    result = parse_robinhood_page(ROBINHOOD_HTML)
    assert result["pe"] == pytest.approx(19.41)
    assert result["pb"] is None
    assert result["dividend_yield_pct"] == pytest.approx(2.44)
    assert result["as_of"] == date(2026, 12, 20)
    assert result["source"] == "robinhood"


def test_parsers_raise_on_unknown_structure() -> None:
    with pytest.raises(DataSourceError):
        parse_ssga_page("<html>nothing</html>")
    with pytest.raises(DataSourceError):
        parse_schwab_page("<table></table>")
    with pytest.raises(DataSourceError):
        parse_ishares_page("<html>nothing</html>")
    with pytest.raises(DataSourceError):
        parse_robinhood_page("<html>nothing</html>")


def test_etf_valuation_db_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_etf.duckdb")
    db.init_schema(conn)
    snapshot = {
        "ticker": "SCHD",
        "pe": 18.21,
        "pb": 3.91,
        "dividend_yield_pct": 2.98,
        "sec_yield_pct": 3.30,
        "eps_growth_pct": None,
        "expense_pct": 0.06,
        "roe_pct": 33.74,
        "as_of": date(2026, 11, 30),
        "source": "schwab",
    }
    assert db.upsert_etf_valuation(conn, "schd", snapshot) == 1
    loaded = db.load_etf_valuation(conn, "schd")
    assert loaded["ticker"] == "SCHD"
    assert loaded["pe"] == pytest.approx(18.21)
    assert loaded["pb"] == pytest.approx(3.91)
    assert loaded["dividend_yield_pct"] == pytest.approx(2.98)
    assert loaded["as_of"] == date(2026, 11, 30)
    assert loaded["eps_growth_pct"] is None
    # 重复写入覆盖而非新增
    db.upsert_etf_valuation(conn, "schd", {**snapshot, "pe": 19.0})
    assert db.load_etf_valuation(conn, "schd")["pe"] == pytest.approx(19.0)
    assert db.load_etf_valuation(conn, "missing") is None
    conn.close()


WISESHEETS_HTML = (
    '<script>{"dividendData":{"symbol":"SCHD","historical":['
    '{"date":"2026-12-09","label":"December 09, 26","adjDividend":0.2798,"dividend":0.2798},'
    '{"date":"2024-09-25","label":"September 25, 24","adjDividend":0.2515,"dividend":0.7545},'
    '{"date":"2017-03-20","label":"March 20, 17","adjDividend":0.10867,"dividend":0.326}'
    ']},"other":1}</script>'
)


def test_parse_wisesheets_dividends() -> None:
    from indexval.adapters.etf import parse_wisesheets_dividends
    frame = parse_wisesheets_dividends(WISESHEETS_HTML)
    assert len(frame) == 3
    assert frame["date"].iloc[0].strftime("%Y-%m-%d") == "2017-03-20"
    assert frame["dividend"].tolist() == pytest.approx([0.10867, 0.2515, 0.2798])
    assert frame["raw_dividend"].tolist() == pytest.approx([0.326, 0.7545, 0.2798])


def test_parse_wisesheets_dividends_invalid() -> None:
    from indexval.adapters.etf import parse_wisesheets_dividends
    with pytest.raises(DataSourceError):
        parse_wisesheets_dividends("<html>nothing</html>")


def test_etf_dividends_db_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_etf_div.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-06-24", "2026-09-23"]),
            "dividend": [0.2525, 0.2665],
        }
    )
    assert db.upsert_etf_dividends(conn, "schd", frame) == 2
    loaded = db.load_etf_dividends(conn, "schd")
    assert len(loaded) == 2
    assert loaded["amount"].tolist() == pytest.approx([0.2525, 0.2665])
    # 重复写入覆盖
    db.upsert_etf_dividends(conn, "schd", frame.tail(1).assign(dividend=[0.27]))
    loaded = db.load_etf_dividends(conn, "schd")
    assert len(loaded) == 2
    assert loaded["amount"].iloc[-1] == pytest.approx(0.27)
    assert db.load_etf_dividends(conn, "spyd").empty
    conn.close()
