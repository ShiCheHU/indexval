"""Nasdaq 官方指数/ETF 行情适配器。

功能：
    抓取 Nasdaq 官网的日频历史行情，用于纳斯达克100（NDX）以及标普500
    的代理价格（SPY）。接口无需 API key，返回最近若干年的日频收盘价。

数据说明：
    - 指数用 assetclass=index（如 NDX）；ETF 用 assetclass=etf（如 SPY）。
    - 返回行按日期倒序，本适配器统一转为升序。
    - SPX 不在 Nasdaq 的该接口中；标普500 的价格使用 SPY ETF 作为代理，
      报告中会注明（PE/ERP 仍来自标普500 指数估值）。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.nasdaq import fetch_nasdaq_history
    client = HttpClient()
    frame = fetch_nasdaq_history(client, "NDX", "2016-01-01", "2026-12-02")
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

try:  # curl_cffi 模拟 Chrome TLS 指纹；普通 requests 访问 Nasdaq 容易读超时
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover - 依赖缺失时退回 HttpClient
    curl_requests = None

NASDAQ_HISTORY_URL = "https://api.nasdaq.com/api/quote/{symbol}/historical"
HISTORY_COLUMNS = ["date", "close", "volume"]


def _format_date(value: str | date | datetime) -> str:
    """把日期格式化为 Nasdaq 接口使用的 YYYY-MM-DD。

    Args:
        value: date/datetime 或字符串。

    Returns:
        YYYY-MM-DD 字符串。
    """
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text


def parse_nasdaq_history(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析 Nasdaq 历史行情 JSON。

    Args:
        payload: 接口返回 JSON，data.tradesTable.rows 为行列表。

    Returns:
        DataFrame，列：date、close、volume。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("Nasdaq 行情返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        message = (payload.get("status") or {}).get("bCodeMessage") or payload.get("message")
        raise DataSourceError(f"Nasdaq 行情没有 data: {message}")
    rows = (data.get("tradesTable") or {}).get("rows") or []
    if not isinstance(rows, list):
        raise DataSourceError("Nasdaq 行情 rows 不是列表")
    if not rows:
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    frame = pd.DataFrame(
        [
            {
                "date": pd.to_datetime(row.get("date"), format="%m/%d/%Y", errors="coerce"),
                "close": pd.to_numeric(
                    str(row.get("close", "")).replace(",", ""), errors="coerce"
                ),
                "volume": pd.to_numeric(
                    str(row.get("volume", "")).replace(",", ""), errors="coerce"
                ),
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


def parse_nasdaq_screener(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析 Nasdaq 股票筛选器（全美股票 + 行业）。

    Args:
        payload: 接口返回 JSON，data.rows 每行含 symbol/sector/industry。

    Returns:
        DataFrame，列：ticker、sector、industry（sector 为 GICS 风格，
        如 Technology / Finance / Consumer Discretionary）。

    Raises:
        DataSourceError: 结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("Nasdaq screener 返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError("Nasdaq screener 没有 data")
    rows = data.get("rows") or []
    if not isinstance(rows, list) or not rows:
        raise DataSourceError("Nasdaq screener rows 为空")
    frame = pd.DataFrame(
        [
            {
                "ticker": str(row.get("symbol") or "").strip().upper(),
                "sector": str(row.get("sector") or "").strip(),
                "industry": str(row.get("industry") or "").strip(),
            }
            for row in rows
            if isinstance(row, Mapping) and row.get("symbol")
        ]
    )
    return frame.drop_duplicates(subset=["ticker"], keep="last").reset_index(drop=True)


def fetch_nasdaq_screener(client: HttpClient) -> pd.DataFrame:
    """抓取 Nasdaq 全美股票筛选器（一次返回全部美股 + GICS 行业）。

    Args:
        client: HTTP 客户端。

    Returns:
        DataFrame，列：ticker、sector、industry。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    url = "https://api.nasdaq.com/api/screener/stocks"
    params = {"tableonly": "true", "limit": "25", "offset": "0", "download": "true"}
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nasdaq.com/",
    }
    if curl_requests is not None:
        try:
            response = curl_requests.get(
                url,
                params=params,
                impersonate="chrome",
                timeout=client.timeout_seconds,
                headers={
                    **headers,
                    "User-Agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
                    ),
                },
            )
            if response.status_code == 200:
                return parse_nasdaq_screener(response.json())
        except Exception:  # noqa: BLE001 - curl_cffi 异常类型随版本变化，失败退回 requests
            pass
    payload = client.get_json(url, params=params, headers=headers)
    return parse_nasdaq_screener(payload)


def fetch_nasdaq_history(
    client: HttpClient,
    symbol: str,
    start_date: str | date,
    end_date: str | date,
    asset_class: str = "index",
    limit: int = 5000,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """抓取 Nasdaq 指数/ETF 日频收盘价。

    Args:
        client: HTTP 客户端。
        symbol: 代码，如 NDX、SPY。
        start_date: 开始日期。
        end_date: 结束日期（该接口通常返回至最新，end_date 仅用于记录）。
        asset_class: index 或 etf。
        limit: 最大返回行数。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close。

    Raises:
        DataSourceError: 请求或解析失败。
    """
    params = {
        "assetclass": asset_class,
        "fromdate": _format_date(start_date),
        "limit": int(limit),
    }
    payload = client.get_json(
        NASDAQ_HISTORY_URL.format(symbol=str(symbol).upper()),
        params=params,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.nasdaq.com/",
        },
    )
    frame = parse_nasdaq_history(payload)
    if not frame.empty and end_date is not None:
        frame = frame[frame["date"] <= pd.Timestamp(end_date)]
    return frame.reset_index(drop=True), payload


def fetch_nasdaq_history_curl(
    symbol: str,
    start_date: str | date,
    end_date: str | date,
    asset_class: str = "etf",
    limit: int = 6000,
    timeout: float = 30.0,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """用 curl_cffi 抓取 Nasdaq 历史行情（requests 读超时时的替代通道）。

    Args:
        symbol: 代码，如 SPYD、SCHD。
        start_date: 开始日期。
        end_date: 结束日期。
        asset_class: index 或 etf。
        limit: 最大返回行数。
        timeout: 超时秒数。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close/volume。

    Raises:
        DataSourceError: curl_cffi 不可用或请求/解析失败。
    """
    if curl_requests is None:
        raise DataSourceError("curl_cffi 不可用，无法抓取 Nasdaq 行情")
    params = {
        "assetclass": str(asset_class),
        "fromdate": _format_date(start_date),
        "limit": int(limit),
    }
    url = NASDAQ_HISTORY_URL.format(symbol=str(symbol).upper())
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nasdaq.com/",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    }
    try:
        response = curl_requests.get(
            url, params=params, impersonate="chrome", timeout=timeout, headers=headers
        )
        if response.status_code != 200:
            raise DataSourceError(
                f"Nasdaq 历史行情 HTTP {response.status_code}: {symbol}"
            )
        payload = response.json()
    except DataSourceError:
        raise
    except Exception as exc:  # noqa: BLE001 - curl_cffi 异常类型随版本变化
        raise DataSourceError(f"Nasdaq 历史行情抓取失败 {symbol}: {exc}") from exc
    frame = parse_nasdaq_history(payload)
    if not frame.empty and end_date is not None:
        frame = frame[frame["date"] <= pd.Timestamp(end_date)]
    return frame.reset_index(drop=True), payload
