"""SPDR（SSGA）ETF 持仓适配器。

功能：
    下载 SPY（SPDR S&P 500 ETF Trust）的每日持仓 Excel，解析成分与权重。
    用于标普500 的“股票持仓比例”展示；权重是 ETF 基金权重，和指数权重
    非常接近，但不是官方指数权重。

数据说明：
    - 文件为 SSGA 官网公开 Excel，首行是基金名，随后有 “Holdings: As of …”；
    - 表头包含 Name / Ticker / Weight / Sector 等列；
    - 本适配器输出 date、stock_code、stock_name、exchange、weight。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.ssga import fetch_spy_holdings
    client = HttpClient()
    frame, content = fetch_spy_holdings(client)
"""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from typing import Any

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

SPY_HOLDINGS_URL = (
    "https://www.ssga.com/us/en/intermediary/library-content/products/"
    "fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"
)
HOLDINGS_COLUMNS = ["date", "stock_code", "stock_name", "exchange", "weight"]


def _parse_as_of(raw: pd.DataFrame) -> date:
    """从 Excel 前几行解析 As of 日期。

    Args:
        raw: 原始 Excel（无表头）。

    Returns:
        日期；解析失败时返回今天。
    """
    for value in raw.iloc[:10].to_numpy().ravel():
        # 不能先 astype(str)：pandas 3 会保留缺失值 NaN（float），re.search 会报错
        match = re.search(r"As of\s+(\d{1,2}-[A-Za-z]{3}-\d{4})", str(value))
        if match:
            try:
                return pd.Timestamp(
                    pd.to_datetime(match.group(1), format="%d-%b-%Y")
                ).date()
            except (TypeError, ValueError):
                break
    return date.today()


def parse_spy_holdings(content: bytes) -> pd.DataFrame:
    """解析 SPY 持仓 Excel。

    Args:
        content: Excel 文件字节。

    Returns:
        DataFrame，列：date、stock_code、stock_name、exchange、weight。

    Raises:
        DataSourceError: 文件无法解析或找不到表头。
    """
    try:
        raw = pd.read_excel(BytesIO(content), header=None)
    except Exception as exc:  # pragma: no cover - 由 Excel 解析器决定异常
        raise DataSourceError(f"SPY 持仓 Excel 解析失败: {exc}") from exc
    if raw.empty or raw.shape[1] < 5:
        raise DataSourceError("SPY 持仓 Excel 结构异常")

    header_rows = raw.index[
        raw.iloc[:, 0].astype(str).str.strip().str.lower() == "name"
    ]
    if len(header_rows) == 0:
        raise DataSourceError("SPY 持仓 Excel 找不到 Name 表头")
    header_index = int(header_rows[0])
    header = [str(value).strip() for value in raw.iloc[header_index].tolist()]
    if "Ticker" not in header or "Weight" not in header:
        raise DataSourceError(f"SPY 持仓 Excel 表头异常: {header}")
    data = raw.iloc[header_index + 1 :].copy()
    data.columns = header
    data = data.rename(
        columns={
            "Name": "stock_name",
            "Ticker": "stock_code",
            "Weight": "weight",
        }
    )
    data["stock_code"] = data["stock_code"].astype(str).str.strip()
    data["stock_name"] = data["stock_name"].astype(str).str.strip()
    data["weight"] = pd.to_numeric(data["weight"], errors="coerce")
    data = data[
        data["stock_code"].notna()
        & (data["stock_code"] != "")
        & (data["stock_code"].str.lower() != "nan")
        & data["weight"].notna()
        & (data["weight"] > 0)
    ]
    if data.empty:
        raise DataSourceError("SPY 持仓 Excel 没有有效成分")
    result = pd.DataFrame(
        {
            "date": _parse_as_of(raw),
            "stock_code": data["stock_code"],
            "stock_name": data["stock_name"],
            "exchange": "US",
            "weight": data["weight"],
        }
    )
    return result.sort_values("weight", ascending=False).reset_index(drop=True)[
        HOLDINGS_COLUMNS
    ]


def fetch_spy_holdings(client: HttpClient) -> tuple[pd.DataFrame, bytes]:
    """下载并解析 SPY 持仓。

    Args:
        client: HTTP 客户端。

    Returns:
        (DataFrame, 原始 Excel 字节)。

    Raises:
        DataSourceError: 下载或解析失败。
    """
    content = client.get_bytes(
        SPY_HOLDINGS_URL,
        headers={"Referer": "https://www.ssga.com/"},
    )
    return parse_spy_holdings(content), content
