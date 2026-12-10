"""东方财富行情适配器（成交量/成交额代理）。

功能：
    抓取东方财富的日频 K 线，用于没有指数成交量数据的市场（例如恒生科技
    用华夏恒生科技ETF 513180 的成交量作为活跃度代理）。

数据说明：
    - secid 形如 `1.513180`（沪市）或 `0.399006`（深市）。
    - 返回的 klines 每行是逗号分隔字符串，字段顺序为：
      date, open, close, high, low, volume, amount, amplitude, change_pct, change, turnover。
    - 本适配器只保留 date/close/volume/turnover，单位保持源站口径。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.eastmoney import fetch_eastmoney_history
    client = HttpClient()
    frame = fetch_eastmoney_history(client, "1.513180", "2020-01-01", "2026-12-09")
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
HISTORY_COLUMNS = ["date", "close", "volume", "turnover"]


def _format_date(value: str | date | datetime) -> str:
    """把日期转换为东方财富接口使用的 YYYYMMDD。

    Args:
        value: date/datetime 或字符串。

    Returns:
        YYYYMMDD 字符串。
    """
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y%m%d")
    text = str(value).strip().replace("-", "")
    return text


def parse_eastmoney_history(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析东方财富 K 线 JSON。

    Args:
        payload: 接口返回 JSON，data.klines 为逗号分隔行。

    Returns:
        DataFrame，列：date、close、volume、turnover。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("东方财富行情返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError(f"东方财富行情没有 data: {payload.get('message')}")
    rows = data.get("klines") or []
    if not isinstance(rows, list):
        raise DataSourceError("东方财富行情 klines 不是列表")
    if not rows:
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    records = []
    for line in rows:
        parts = str(line).split(",")
        if len(parts) < 7:
            continue
        records.append(
            {
                "date": pd.to_datetime(parts[0], errors="coerce"),
                "close": pd.to_numeric(parts[2], errors="coerce"),
                "volume": pd.to_numeric(parts[5], errors="coerce"),
                "turnover": pd.to_numeric(parts[6], errors="coerce"),
            }
        )
    frame = pd.DataFrame(records)
    if frame.empty:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    frame = (
        frame.dropna(subset=["date", "close"])
        .drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")
    )
    return frame.reset_index(drop=True)[HISTORY_COLUMNS]


def fetch_eastmoney_history(
    client: HttpClient,
    secid: str,
    start_date: str | date,
    end_date: str | date,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取东方财富日频行情。

    Args:
        client: HTTP 客户端。
        secid: 东方财富证券标识，如 1.513180。
        start_date: 开始日期。
        end_date: 结束日期。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close/volume/turnover。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    params = {
        "secid": str(secid),
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": "1",
        "beg": _format_date(start_date),
        "end": _format_date(end_date),
    }
    payload = client.get_json(
        EASTMONEY_KLINE_URL,
        params=params,
        headers={"Referer": "https://quote.eastmoney.com/"},
    )
    return parse_eastmoney_history(payload), payload


INDUSTRY_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"


def fetch_stock_industries(
    client: HttpClient,
    stock_codes: list[str],
    batch_size: int = 60,
) -> pd.DataFrame:
    """批量抓取个股所属行业（东方财富 f100 字段）。

    Args:
        client: HTTP 客户端。
        stock_codes: 股票代码列表（6 位，如 600000/000001）。
        batch_size: 每批请求的股票数。

    Returns:
        DataFrame，列：stock_code、industry；未命中的行不会出现。
    """
    records: list[dict[str, str]] = []
    for start in range(0, len(stock_codes), batch_size):
        batch = stock_codes[start : start + batch_size]
        secids = ",".join(
            f"{'1' if code.startswith(('6', '9', '5')) else '0'}.{code}"
            for code in batch
        )
        payload = client.get_json(
            INDUSTRY_URL,
            params={"secids": secids, "fields": "f12,f100"},
            headers={"Referer": "https://quote.eastmoney.com/"},
        )
        data = (payload or {}).get("data") or {}
        for item in data.get("diff") or []:
            code = str(item.get("f12", "")).strip()
            industry = str(item.get("f100") or "").strip()
            if code and industry and industry != "-":
                records.append({"stock_code": code, "industry": industry})
    if not records:
        return pd.DataFrame(columns=["stock_code", "industry"])
    return pd.DataFrame(records).drop_duplicates(subset=["stock_code"], keep="last")
