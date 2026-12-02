"""中美国债收益率适配器（东方财富数据中心）。

功能：
    抓取中国/美国 2/5/10/30 年期国债收益率日频数据，本项目主要使用
    cn_10y 与 us_10y 作为 ERP、格雷厄姆公式的基准利率。

数据源：
    东方财富网-数据中心-经济数据-中美国债收益率
    https://data.eastmoney.com/cjsj/zmgzsyl.html
    接口字段 EMM00166466 = 中国 10 年期，EMG00001310 = 美国 10 年期。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.rates import fetch_eastmoney_yields
    client = HttpClient()
    rates, raw_pages = fetch_eastmoney_yields(client, start_date="2005-01-01")
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

YIELD_URL = "https://datacenter.eastmoney.com/api/data/get"
YIELD_TOKEN = "894050c76af8597a853f5b408b759f5d"
PAGE_SIZE = 500

RATE_COLUMNS = ["date", "cn_10y", "us_10y"]


def _format_date(value: str | date | datetime) -> str:
    """把日期转换为 YYYY-MM-DD。

    Args:
        value: date/datetime 或 YYYY-MM-DD/YYYYMMDD 字符串。

    Returns:
        YYYY-MM-DD 字符串。
    """
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text


def parse_eastmoney_yields(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析一页国债收益率数据。

    Args:
        payload: 东方财富接口返回。

    Returns:
        DataFrame，列：date、cn_10y、us_10y。

    Raises:
        DataSourceError: 返回结构异常。
    """
    if not isinstance(payload, Mapping) or "result" not in payload:
        raise DataSourceError("国债收益率接口返回缺少 result")
    result = payload.get("result") or {}
    rows = result.get("data") or []
    if not isinstance(rows, list):
        raise DataSourceError("国债收益率 data 不是列表")
    if not rows:
        return pd.DataFrame(columns=RATE_COLUMNS)
    frame = pd.DataFrame(rows)
    if "SOLAR_DATE" not in frame.columns:
        raise DataSourceError("国债收益率缺少 SOLAR_DATE 字段")
    parsed = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["SOLAR_DATE"], errors="coerce").dt.normalize(),
            "cn_10y": pd.to_numeric(frame.get("EMM00166466"), errors="coerce"),
            "us_10y": pd.to_numeric(frame.get("EMG00001310"), errors="coerce"),
        }
    )
    parsed = parsed.dropna(subset=["date"]).drop_duplicates(subset=["date"], keep="last")
    return parsed.sort_values("date").reset_index(drop=True)[RATE_COLUMNS]


def _request_page(client: HttpClient, page: int) -> Mapping[str, Any]:
    """请求一页收益率数据。

    Args:
        client: HTTP 客户端。
        page: 页码（从 1 开始）。

    Returns:
        接口 JSON。

    Raises:
        DataSourceError: 请求失败。
    """
    params = {
        "type": "RPTA_WEB_TREASURYYIELD",
        "sty": "ALL",
        "st": "SOLAR_DATE",
        "sr": "-1",
        "token": YIELD_TOKEN,
        "p": str(page),
        "ps": str(PAGE_SIZE),
        "pageNo": str(page),
        "pageNum": str(page),
    }
    payload = client.get_json(YIELD_URL, params=params)
    if not isinstance(payload, Mapping):
        raise DataSourceError("国债收益率接口返回不是映射")
    return payload


def fetch_eastmoney_yields(
    client: HttpClient,
    start_date: str | date,
    end_date: str | date | None = None,
    max_pages: int = 200,
) -> tuple[pd.DataFrame, list[Mapping[str, Any]]]:
    """抓取国债收益率历史（按页拉取，遇到起始日期即停止）。

    Args:
        client: HTTP 客户端。
        start_date: 需要的最早日期。
        end_date: 可选的最晚日期（默认今天，由接口决定）。
        max_pages: 最大页数保护。

    Returns:
        (DataFrame, 原始页列表)：DataFrame 列 date/cn_10y/us_10y，按日期升序。

    Raises:
        DataSourceError: 接口异常或页数超过保护上限。
    """
    start_text = _format_date(start_date)
    end_text = _format_date(end_date) if end_date is not None else None

    frames: list[pd.DataFrame] = []
    raw_pages: list[Mapping[str, Any]] = []
    total_pages = 1
    page = 1
    while page <= total_pages and page <= max_pages:
        payload = _request_page(client, page)
        raw_pages.append(payload)
        result = payload.get("result") or {}
        total_pages = int(result.get("pages") or 1)
        frame = parse_eastmoney_yields(payload)
        if frame.empty:
            break
        frames.append(frame)
        oldest = frame["date"].min()
        if oldest is not None and pd.notna(oldest) and oldest.strftime("%Y-%m-%d") <= start_text:
            break
        page += 1

    if page > max_pages:
        raise DataSourceError(f"国债收益率超过最大页数保护: {max_pages}")

    if not frames:
        return pd.DataFrame(columns=RATE_COLUMNS), raw_pages
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.drop_duplicates(subset=["date"], keep="last").sort_values("date")
    combined = combined[combined["date"] >= pd.Timestamp(start_text)]
    if end_text:
        combined = combined[combined["date"] <= pd.Timestamp(end_text)]
    return combined.reset_index(drop=True)[RATE_COLUMNS], raw_pages
