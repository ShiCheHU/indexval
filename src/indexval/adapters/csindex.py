"""中证指数官网数据适配器。

功能：
    抓取并解析中证指数的历史行情/滚动 PE、最新指数估值（PE、股息率）、
    当前成分股与权重。历史 PE 来自官方 index-perf 接口，是项目当前最重要的
    A 股数据源；成分/权重文件为官网静态 Excel（当前时点）。

数据说明：
    - index-perf 返回日期、收盘、滚动市盈率（peg）、样本数量；PE 历史起点
      因指数而异（沪深300/中证500 约 2011-06，A50 约 2023-12）。
    - indicator.xls 只有最近约 20 个交易日，字段为 PE1/PE2（总股本/计算用
      股本口径）与股息率1/2，不含 PB。
    - cons.xls / closeweight.xls 为当前成分/权重，不是历史时点文件。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.csindex import fetch_index_perf, fetch_indicator
    client = HttpClient()
    daily, raw = fetch_index_perf(client, "000300", "2011-01-01", "2026-12-31")
    latest, raw_xls = fetch_indicator(client, "000300")
"""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

PERF_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
INDICATOR_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
    "autofile/indicator/{code}indicator.xls"
)
CONS_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
    "autofile/cons/{code}cons.xls"
)
WEIGHT_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
    "autofile/closeweight/{code}closeweight.xls"
)

PERF_COLUMNS = ["date", "close", "pe_ttm", "volume", "turnover", "cons_number"]
INDICATOR_COLUMNS = ["date", "index_code", "pe1", "pe2", "dy1", "dy2"]
CONS_COLUMNS = ["date", "index_code", "stock_code", "stock_name", "exchange"]
WEIGHT_COLUMNS = ["date", "index_code", "stock_code", "stock_name", "exchange", "weight"]


def _format_date(value: str | date | datetime) -> str:
    """把日期转换为中证接口使用的 YYYYMMDD。

    Args:
        value: date/datetime 或 YYYY-MM-DD/YYYYMMDD 字符串。

    Returns:
        YYYYMMDD 字符串。

    Raises:
        ValueError: 无法识别的日期格式。
    """
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y%m%d")
    text = str(value).strip()
    if len(text) == 10 and text[4] in {"-", "/"}:
        return text.replace("-", "").replace("/", "")
    if len(text) == 8 and text.isdigit():
        return text
    raise ValueError(f"无法识别的日期: {value!r}")


def _require_success(payload: Mapping[str, Any], url: str) -> None:
    """检查中证 JSON 接口的 success 标志。

    Args:
        payload: 接口返回的 JSON。
        url: 请求地址，用于报错。

    Returns:
        None

    Raises:
        DataSourceError: 接口返回失败。
    """
    if payload.get("success") is False or str(payload.get("code")) not in {"200", "None"}:
        raise DataSourceError(
            f"中证接口返回失败: {url}: {payload.get('code')} {payload.get('msg')}"
        )


def parse_index_perf(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析 index-perf 接口返回。

    Args:
        payload: 接口 JSON，需包含 data 列表。

    Returns:
        DataFrame，列：date、close、pe_ttm、volume、turnover、cons_number。

    Raises:
        DataSourceError: 返回结构不符合预期。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("index-perf 返回不是映射")
    if payload.get("success") is False:
        raise DataSourceError(f"index-perf 返回失败: {payload.get('msg')}")
    rows = payload.get("data") or []
    if not isinstance(rows, list):
        raise DataSourceError("index-perf 的 data 不是列表")
    if not rows:
        return pd.DataFrame(columns=PERF_COLUMNS)
    frame = pd.DataFrame(rows)
    expected = {"tradeDate", "close", "peg"}
    if not expected.issubset(frame.columns):
        raise DataSourceError(f"index-perf 缺少字段: {sorted(expected - set(frame.columns))}")
    result = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["tradeDate"], format="%Y%m%d", errors="coerce"),
            "close": pd.to_numeric(frame.get("close"), errors="coerce"),
            "pe_ttm": pd.to_numeric(frame.get("peg"), errors="coerce"),
            "volume": pd.to_numeric(frame.get("tradingVol"), errors="coerce"),
            "turnover": pd.to_numeric(frame.get("tradingValue"), errors="coerce"),
            "cons_number": pd.to_numeric(frame.get("consNumber"), errors="coerce"),
        }
    )
    result = result.dropna(subset=["date"]).drop_duplicates(subset=["date"], keep="last")
    return result.sort_values("date").reset_index(drop=True)[PERF_COLUMNS]


def fetch_index_perf(
    client: HttpClient,
    index_code: str,
    start_date: str | date,
    end_date: str | date,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取指数历史行情与滚动 PE。

    Args:
        client: HTTP 客户端。
        index_code: 中证指数代码（如 000300、H30269）。
        start_date: 开始日期。
        end_date: 结束日期。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列为 date/close/pe_ttm/cons_number。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    params = {
        "indexCode": str(index_code),
        "startDate": _format_date(start_date),
        "endDate": _format_date(end_date),
    }
    payload = client.get_json(PERF_URL, params=params)
    return parse_index_perf(payload), payload


def parse_indicator(content: bytes) -> pd.DataFrame:
    """解析最新指数估值 Excel（indicator.xls）。

    文件列顺序为：日期、指数代码、中英文全称/简称、市盈率1、市盈率2、
    股息率1、股息率2。市盈率1 为总股本口径，市盈率2 为计算用股本口径。

    Args:
        content: Excel 文件字节。

    Returns:
        DataFrame，列：date、index_code、pe1、pe2、dy1、dy2。

    Raises:
        DataSourceError: 文件无法解析或列数异常。
    """
    try:
        frame = pd.read_excel(BytesIO(content))
    except Exception as exc:  # pragma: no cover - 由 Excel 解析器决定异常
        raise DataSourceError(f"指数估值 Excel 解析失败: {exc}") from exc
    if frame.shape[1] < 10:
        raise DataSourceError(f"指数估值 Excel 列数异常: {frame.shape[1]}")
    result = pd.DataFrame(
        {
            "date": pd.to_datetime(frame.iloc[:, 0], format="%Y%m%d", errors="coerce"),
            "index_code": frame.iloc[:, 1].astype(str),
            "pe1": pd.to_numeric(frame.iloc[:, 6], errors="coerce"),
            "pe2": pd.to_numeric(frame.iloc[:, 7], errors="coerce"),
            "dy1": pd.to_numeric(frame.iloc[:, 8], errors="coerce"),
            "dy2": pd.to_numeric(frame.iloc[:, 9], errors="coerce"),
        }
    )
    result = result.dropna(subset=["date"]).drop_duplicates(subset=["date"], keep="last")
    return result.sort_values("date").reset_index(drop=True)[INDICATOR_COLUMNS]


def fetch_indicator(client: HttpClient, index_code: str) -> tuple[pd.DataFrame, bytes]:
    """抓取最新指数估值 Excel。

    Args:
        client: HTTP 客户端。
        index_code: 中证指数代码。

    Returns:
        (DataFrame, 原始字节)：DataFrame 列为 date/index_code/pe1/pe2/dy1/dy2。
    """
    url = INDICATOR_URL.format(code=str(index_code))
    content = client.get_bytes(url)
    return parse_indicator(content), content


def _normalize_stock_code(value: Any) -> str | None:
    """把 Excel 中可能被读成数字的股票代码还原为 6 位字符串。

    Args:
        value: 原始单元格值。

    Returns:
        6 位代码字符串；缺失返回 None。
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def parse_constituents(content: bytes) -> pd.DataFrame:
    """解析当前成分股 Excel（cons.xls）。

    Args:
        content: Excel 文件字节。

    Returns:
        DataFrame，列：date、index_code、stock_code、stock_name、exchange。
    """
    frame = pd.read_excel(BytesIO(content))
    if frame.shape[1] < 9:
        raise DataSourceError(f"成分股 Excel 列数异常: {frame.shape[1]}")
    result = pd.DataFrame(
        {
            "date": pd.to_datetime(frame.iloc[:, 0], format="%Y%m%d", errors="coerce"),
            "index_code": frame.iloc[:, 1].astype(str),
            "stock_code": frame.iloc[:, 4].map(_normalize_stock_code),
            "stock_name": frame.iloc[:, 5].astype(str),
            "exchange": frame.iloc[:, 7].astype(str),
        }
    )
    result = result.dropna(subset=["date", "stock_code"])
    return result.sort_values(["date", "stock_code"]).reset_index(drop=True)[CONS_COLUMNS]


def parse_weights(content: bytes) -> pd.DataFrame:
    """解析当前权重 Excel（closeweight.xls）。

    Args:
        content: Excel 文件字节。

    Returns:
        DataFrame，列：date、index_code、stock_code、stock_name、exchange、weight。
    """
    frame = pd.read_excel(BytesIO(content))
    if frame.shape[1] < 10:
        raise DataSourceError(f"权重 Excel 列数异常: {frame.shape[1]}")
    result = pd.DataFrame(
        {
            "date": pd.to_datetime(frame.iloc[:, 0], format="%Y%m%d", errors="coerce"),
            "index_code": frame.iloc[:, 1].astype(str),
            "stock_code": frame.iloc[:, 4].map(_normalize_stock_code),
            "stock_name": frame.iloc[:, 5].astype(str),
            "exchange": frame.iloc[:, 7].astype(str),
            "weight": pd.to_numeric(frame.iloc[:, 9], errors="coerce"),
        }
    )
    result = result.dropna(subset=["date", "stock_code"])
    return result.sort_values(["date", "stock_code"]).reset_index(drop=True)[WEIGHT_COLUMNS]


def fetch_constituents(client: HttpClient, index_code: str) -> tuple[pd.DataFrame, bytes]:
    """抓取当前成分股 Excel。

    Args:
        client: HTTP 客户端。
        index_code: 中证指数代码。

    Returns:
        (DataFrame, 原始字节)。
    """
    content = client.get_bytes(CONS_URL.format(code=str(index_code)))
    return parse_constituents(content), content


def fetch_weights(client: HttpClient, index_code: str) -> tuple[pd.DataFrame, bytes]:
    """抓取当前权重 Excel。

    Args:
        client: HTTP 客户端。
        index_code: 中证指数代码。

    Returns:
        (DataFrame, 原始字节)。
    """
    content = client.get_bytes(WEIGHT_URL.format(code=str(index_code)))
    return parse_weights(content), content
