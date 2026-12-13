"""国证指数（CNI）行情适配器。

功能：
    抓取国证指数系列的日频行情（收盘点位），用于创业板等不在中证官网
    估值接口覆盖范围内的指数。估值（PE/PB/ROE）由蛋卷适配器补充。

数据说明：
    - 接口返回的 data.data 是二维数组，字段顺序由 data.item 给出：
      timestamp/current/high/open/low/close/...
    - 返回结果通常按日期倒序，本适配器统一转为升序。
    - 399006 为创业板指价格指数，399606 为创业板 R（全收益），
      两者收益差可用于推导历史股息率。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.cni import fetch_cni_index_history
    client = HttpClient()
    frame = fetch_cni_index_history(client, "399006", "2015-01-01", "2026-12-02")
"""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

CNI_HISTORY_URL = (
    "https://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat"
)
HISTORY_COLUMNS = ["date", "close", "volume", "turnover"]


def _format_date(value: str | date | datetime) -> str:
    """把日期转换为国证接口使用的 YYYY-MM-DD。

    Args:
        value: date/datetime 或字符串。

    Returns:
        YYYY-MM-DD 字符串。

    Raises:
        ValueError: 无法识别日期。
    """
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if len(text) == 10:
        return text
    raise ValueError(f"无法识别的日期: {value!r}")


def parse_cni_history(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析国证指数日频行情。

    Args:
        payload: 接口返回 JSON，data.data 为二维数组。

    Returns:
        DataFrame，列：date、close。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("国证行情返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError(f"国证行情没有 data: {payload.get('message')}")
    items = data.get("item") or []
    rows = data.get("data") or []
    if not isinstance(rows, list):
        raise DataSourceError("国证行情 data 不是列表")
    if not rows:
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    try:
        item_names = list(items)
        date_index = item_names.index("timestamp")
        close_index = item_names.index("close")
    except ValueError as exc:
        raise DataSourceError(f"国证行情缺少 timestamp/close 字段: {items}") from exc
    volume_index = item_names.index("volume") if "volume" in item_names else None
    turnover_index = item_names.index("amount") if "amount" in item_names else None

    def _cell(row: list[Any] | tuple[Any, ...], index: int | None) -> Any:
        """安全读取一行的可选字段。"""
        if index is None or len(row) <= index:
            return None
        return row[index]

    frame = pd.DataFrame(
        [
            {
                "date": pd.to_datetime(row[date_index], errors="coerce"),
                "close": pd.to_numeric(row[close_index], errors="coerce"),
                "volume": pd.to_numeric(_cell(row, volume_index), errors="coerce"),
                "turnover": pd.to_numeric(_cell(row, turnover_index), errors="coerce"),
            }
            for row in rows
            if isinstance(row, (list, tuple)) and len(row) > max(date_index, close_index)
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


def fetch_cni_index_history(
    client: HttpClient,
    index_code: str,
    start_date: str | date,
    end_date: str | date,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取国证指数日频收盘价。

    Args:
        client: HTTP 客户端。
        index_code: 国证指数代码，如 399006、399606。
        start_date: 开始日期。
        end_date: 结束日期。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    params = {
        "indexCode": str(index_code),
        "startDate": _format_date(start_date),
        "endDate": _format_date(end_date),
    }
    payload = client.get_json(CNI_HISTORY_URL, params=params)
    return parse_cni_history(payload), payload


CNI_CONS_URL = "https://www.cnindex.com.cn/sample-detail/detail"
CONS_COLUMNS = ["date", "stock_code", "stock_name", "exchange", "industry", "weight"]


def parse_cni_constituents(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析国证指数当前成分与权重。

    Args:
        payload: sample-detail 接口 JSON，data.rows 为成分列表。

    Returns:
        DataFrame，列：date、stock_code、stock_name、exchange、weight。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("国证成分返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError(f"国证成分没有 data: {payload.get('message')}")
    rows = data.get("rows") or []
    if not isinstance(rows, list):
        raise DataSourceError("国证成分 rows 不是列表")
    if not rows:
        return pd.DataFrame(columns=CONS_COLUMNS)
    frame = pd.DataFrame(
        [
            {
                "date": pd.to_datetime(row.get("dateStr"), errors="coerce"),
                "stock_code": str(row.get("seccode", "")).strip(),
                "stock_name": str(row.get("secname", "")).strip(),
                "exchange": "CN",
                "industry": str(row.get("trade") or "").strip(),
                "weight": pd.to_numeric(row.get("weight"), errors="coerce"),
            }
            for row in rows
            if isinstance(row, Mapping) and row.get("seccode")
        ]
    )
    frame = frame.dropna(subset=["date", "stock_code", "weight"]).sort_values(
        "weight", ascending=False
    )
    return frame.reset_index(drop=True)[CONS_COLUMNS]


def fetch_cni_constituents(
    client: HttpClient,
    index_code: str,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取国证指数当前成分与权重。

    Args:
        client: HTTP 客户端。
        index_code: 国证指数代码，如 399006。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列见 CONS_COLUMNS。
    """
    params = {
        "indexcode": str(index_code),
        "pageNum": 1,
        "rows": 5000,
        "dateStr": "",
    }
    payload = client.get_json(CNI_CONS_URL, params=params)
    return parse_cni_constituents(payload), payload


CNI_FULL_URL = "https://www.cnindex.com.cn/sample-detail/download"


def parse_cni_full_constituents(content: bytes) -> pd.DataFrame:
    """解析国证完整成分表 Excel（sample-detail/download 导出）。

    国证公开的权重只有前十大，其余成分权重为“--”（本函数置为 NaN）。

    Args:
        content: Excel 字节（.xls）。

    Returns:
        DataFrame，列与 CONS_COLUMNS 一致；无权重成分的 weight 为 NaN。

    Raises:
        DataSourceError: 文件结构异常。
    """
    try:
        raw = pd.read_excel(BytesIO(content), header=None)
    except Exception as exc:  # pragma: no cover - 由 Excel 解析器决定异常
        raise DataSourceError(f"国证成分 Excel 解析失败: {exc}") from exc
    if raw.empty or raw.shape[1] < 5:
        raise DataSourceError("国证成分 Excel 结构异常")
    header = [str(value).strip() for value in raw.iloc[0].tolist()]
    if header[0] != "日期" or header[1] != "样本代码":
        raise DataSourceError(f"国证成分 Excel 表头异常: {header[:3]}")
    data = raw.iloc[1:].copy()
    data.columns = ["date", "stock_code", "stock_name", "industry", "weight"]
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(data["date"], errors="coerce"),
            "stock_code": data["stock_code"].astype(str).str.strip(),
            "stock_name": data["stock_name"].astype(str).str.strip(),
            "exchange": "CN",
            "industry": data["industry"].astype(str).str.strip(),
            "weight": pd.to_numeric(data["weight"], errors="coerce"),
        }
    )
    frame = frame.dropna(subset=["date", "stock_code"]).drop_duplicates(
        subset=["stock_code"], keep="last"
    )
    return frame.reset_index(drop=True)[CONS_COLUMNS]


def fetch_cni_full_constituents(
    client: HttpClient,
    index_code: str,
) -> tuple[pd.DataFrame, bytes]:
    """抓取国证指数完整成分表（全部成分 + 行业；权重仅前十大公开）。

    Args:
        client: HTTP 客户端。
        index_code: 国证指数代码，如 399006。

    Returns:
        (DataFrame, 原始 Excel 字节)。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    content = client.get_bytes(
        CNI_FULL_URL,
        params={"indexcode": str(index_code)},
        headers={"Referer": "https://www.cnindex.com.cn/"},
    )
    return parse_cni_full_constituents(content), content
