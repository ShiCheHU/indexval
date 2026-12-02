"""恒生指数公司（HSI）行情适配器。

功能：
    抓取恒生指数公司官网的指数历史点位（valueHistoryPub），用于恒生科技
    等港股指数。估值（PE/PB/ROE/股息率）由蛋卷适配器补充。

数据说明：
    - 接口为 HSI 官网公开的 product-data API，无需登录。
    - indexCodes 使用 HSI 内部代码：恒生科技为 02083.00。
    - valueHistoryPub 一般返回最近约 5 年日频收盘；更早历史需另找来源。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.hsi import fetch_hsi_index_history
    client = HttpClient()
    frame = fetch_hsi_index_history(client, "02083.00", "2021-01-01", "2026-12-02")
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

HSI_HISTORY_URL = (
    "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
    "product-data/pub/indexes/metadata/v2"
)
HISTORY_COLUMNS = ["date", "close"]


def parse_hsi_history(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析 HSI valueHistoryPub 返回。

    Args:
        payload: 接口 JSON，data[0].valueHistory 为日期/收盘列表。

    Returns:
        DataFrame，列：date、close。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("HSI 行情返回不是映射")
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise DataSourceError(f"HSI 行情没有 data: {payload.get('message')}")
    series = data[0] if isinstance(data[0], Mapping) else {}
    rows = series.get("valueHistory") or []
    if not isinstance(rows, list):
        raise DataSourceError("HSI 行情 valueHistory 不是列表")
    if not rows:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    frame = pd.DataFrame(
        [
            {
                "date": pd.to_datetime(row.get("date"), errors="coerce"),
                "close": pd.to_numeric(row.get("close"), errors="coerce"),
            }
            for row in rows
            if isinstance(row, Mapping)
        ]
    )
    if frame.empty:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    frame = (
        frame.dropna(subset=["date", "close"])
        .drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")
    )
    return frame.reset_index(drop=True)[HISTORY_COLUMNS]


def fetch_hsi_index_history(
    client: HttpClient,
    index_code: str,
    start_date: str | date,
    end_date: str | date,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取 HSI 指数历史点位。

    Args:
        client: HTTP 客户端。
        index_code: HSI 内部代码，如 02083.00。
        start_date: 开始日期（接口返回后按此过滤）。
        end_date: 结束日期（接口返回后按此过滤）。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    params = {
        "data": "valueHistoryPub",
        "language": "en-hk",
        "indexCodes": str(index_code),
    }
    payload = client.get_json(
        HSI_HISTORY_URL,
        params=params,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.hsi.com.hk/",
        },
    )
    frame = parse_hsi_history(payload)
    if not frame.empty:
        frame = frame[
            (frame["date"] >= pd.Timestamp(start_date))
            & (frame["date"] <= pd.Timestamp(end_date))
        ]
    return frame.reset_index(drop=True), payload
