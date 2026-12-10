"""新浪 VIX 行情解析测试（合成文本，不访问网络）。"""

from __future__ import annotations

from datetime import date

import pytest

from indexval.adapters.base import DataSourceError
from indexval.adapters.sina import parse_sina_quote

SAMPLE = (
    'var hq_str_znb_VIX="VIX恐慌指数,21.4200,0.70,3.38,,,'
    '2026-12-10,23:12:46,21.7000,20.7200,22.2700,19.8900,0";\n'
)


def test_parse_sina_quote() -> None:
    result = parse_sina_quote(SAMPLE, "znb_VIX")
    assert result["name"] == "VIX恐慌指数"
    assert result["price"] == pytest.approx(21.42)
    assert result["change_pct"] == pytest.approx(3.38)
    assert result["prev_close"] == pytest.approx(20.72)
    assert result["quote_date"] == date(2026, 12, 10)


def test_parse_sina_quote_empty() -> None:
    result = parse_sina_quote('var hq_str_znb_VIX="";\n', "znb_VIX")
    assert result["price"] is None
    assert result["quote_date"] is None


def test_parse_sina_quote_invalid() -> None:
    with pytest.raises(DataSourceError):
        parse_sina_quote("var hq_str_other='x';", "znb_VIX")
