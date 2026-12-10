"""新浪财经 VIX 恐慌指数适配器。

功能：
    抓取 CBOE VIX（标普500 期权隐含波动率，30 天预期年化波动）的最新报价，
    作为美股“恐慌指数”的外部参考。

说明：
    - VIX 是期权市场定价的未来波动率，衡量避险情绪；与本项目自算的“恐慌度”
      （近 30 日下跌日成交额占比）口径不同，报告中并列展示。
    - 接口为新浪全球指数行情 `hq.sinajs.cn/list=znb_VIX`，免费、无 key，
      返回格式：
      `VIX恐慌指数,21.42,0.70,3.38,,,2026-12-10,23:12:46,21.70,20.72,22.27,19.89,0`
      字段依次为：名称、最新价、涨跌额、涨跌幅、买价、卖价、日期、时间、
      开盘价、昨收、最高、最低。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.sina import fetch_sina_vix
    client = HttpClient()
    info = fetch_sina_vix(client)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

from indexval.adapters.base import DataSourceError, HttpClient

SINA_QUOTE_URL = "https://hq.sinajs.cn/list={symbol}"


def parse_sina_quote(text: str, symbol: str) -> dict[str, Any]:
    """解析新浪行情字符串（var hq_str_XXX="..."; 形式）。

    Args:
        text: 接口返回文本。
        symbol: 请求的代码（如 znb_VIX）。

    Returns:
        {"symbol", "name", "price", "change_pct", "prev_close", "quote_date"}；
        空行情时数值字段为 None。

    Raises:
        DataSourceError: 文本格式异常。
    """
    marker = f'hq_str_{symbol}="'
    if marker not in text:
        raise DataSourceError(f"新浪行情缺少 {symbol} 字段: {text[:80]}")
    payload = text.split(marker, 1)[1].split('"', 1)[0]
    parts = payload.split(",")
    if not parts or not parts[0]:
        return {
            "symbol": symbol,
            "name": symbol,
            "price": None,
            "change_pct": None,
            "prev_close": None,
            "quote_date": None,
        }

    def _num(value: str) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number == number else None

    quote_date: date | None = None
    if len(parts) > 6 and parts[6]:
        try:
            quote_date = datetime.strptime(parts[6], "%Y-%m-%d").date()
        except ValueError:
            quote_date = None
    return {
        "symbol": symbol,
        "name": parts[0],
        "price": _num(parts[1]) if len(parts) > 1 else None,
        "change_pct": _num(parts[3]) if len(parts) > 3 else None,
        "prev_close": _num(parts[9]) if len(parts) > 9 else None,
        "quote_date": quote_date,
    }


def fetch_sina_vix(client: HttpClient) -> dict[str, Any]:
    """抓取 VIX 恐慌指数最新报价。

    Args:
        client: HTTP 客户端。

    Returns:
        parse_sina_quote 的结果。

    Raises:
        DataSourceError: 请求失败或解析失败。
    """
    text = client.get_text(
        SINA_QUOTE_URL.format(symbol="znb_VIX"),
        headers={"Referer": "https://finance.sina.com.cn/"},
    )
    return parse_sina_quote(text, "znb_VIX")
