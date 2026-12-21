"""Damodaran 行业数据适配器（行业股权成本与基本面增速）。

功能：
    抓取 NYU Stern 的 Aswath Damodaran 公开发布的行业数据（每年 1 月更新）：
    - wacc.xls（美国公司）：分行业股权成本/资本成本；
    - waccemerg.xls（新兴市场公司）：分行业股权成本/资本成本，含国家风险溢价，
      适合中国/香港上市公司的行业；
    - fundgr.xls（美国公司）：分行业基本面（可持续）增速 = ROE × 留存率。

用途：
    行业股权成本换算为行业“无增长合理 PE”（= 100 / 股权成本），与行业增速一起
    按 Gordon 模型计算各行业合理 PE，再按指数行业权重合成“等效合理 PE”。

数据说明：
    - 文件为老式 .xls，首个工作表是变量说明，数据在 'Industry Averages' 表；
    - 表头行第一个单元格为 'Industry Name'；
    - 数值以小数存储（0.0935 = 9.35%），本适配器统一转为百分数；
    - 'Total Market' 行不是行业，解析时剔除。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.damodaran import fetch_damodaran_metrics
    client = HttpClient()
    metrics, files = fetch_damodaran_metrics(client)
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

try:  # curl_cffi 模拟 Chrome TLS 指纹；普通 requests 访问 Nasdaq 容易读超时
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover - 依赖缺失时退回 HttpClient
    curl_requests = None

WACC_URLS = {
    "us": "https://www.stern.nyu.edu/~adamodar/pc/datasets/wacc.xls",
    "emerging": "https://www.stern.nyu.edu/~adamodar/pc/datasets/waccemerg.xls",
}
FUNDGR_URL = "https://www.stern.nyu.edu/~adamodar/pc/datasets/fundgr.xls"

WACC_COLUMNS = [
    "universe",
    "industry",
    "n_firms",
    "beta",
    "cost_of_equity",
    "cost_of_capital",
    "updated_at",
]
GROWTH_COLUMNS = ["industry", "growth_pct"]

_HEADER = "Industry Name"
_TOTAL_ROWS = {"Total Market", "Total Market (without financials)"}


def _find_header(raw: pd.DataFrame) -> int:
    """定位数据表头行（第一个单元格为 Industry Name）。

    Args:
        raw: 无表头的原始工作表。

    Returns:
        表头行号。

    Raises:
        DataSourceError: 找不到表头。
    """
    for position in range(len(raw)):
        if str(raw.iloc[position, 0]).strip() == _HEADER:
            return position
    raise DataSourceError(f"Damodaran 文件找不到 {_HEADER!r} 表头")


def _header_row(raw: pd.DataFrame, position: int) -> list[str]:
    """把表头行规范化为列名列表（未知列用列位置命名）。"""
    return [
        str(value).strip() if str(value).strip() != "nan" else f"col{index}"
        for index, value in enumerate(raw.iloc[position].tolist())
    ]


def _updated_at(raw: pd.DataFrame) -> datetime | None:
    """从工作表前几行解析 Date updated 单元格。

    Args:
        raw: 无表头的原始工作表。

    Returns:
        datetime；找不到返回 None。
    """
    for row in range(min(4, len(raw))):
        if str(raw.iloc[row, 0]).strip() == "Date updated:":
            try:
                stamp = pd.to_datetime(raw.iloc[row, 1], errors="coerce")
            except (TypeError, ValueError):  # pragma: no cover - 防御性分支
                continue
            if pd.notna(stamp):
                return stamp
            return None
    return None


def parse_wacc_sheet(raw: pd.DataFrame, universe: str) -> pd.DataFrame:
    """解析股权成本工作表的 'Industry Averages' 表。

    Args:
        raw: 无表头原始工作表（pd.read_excel(..., header=None) 的结果）。
        universe: us | emerging。

    Returns:
        DataFrame，列：universe、industry、n_firms、beta、cost_of_equity、
        cost_of_capital、updated_at。数值为百分数。

    Raises:
        DataSourceError: 结构不符合预期。
    """
    if raw is None or raw.empty:
        raise DataSourceError("Damodaran 工作表为空")
    header_pos = _find_header(raw)
    header = _header_row(raw, header_pos)
    data = raw.iloc[header_pos + 1 :].copy()
    data.columns = header
    data = data[data[_HEADER].astype(str).str.strip() != ""]
    data = data[~data[_HEADER].astype(str).str.strip().isin(_TOTAL_ROWS)]
    if data.empty:
        raise DataSourceError("Damodaran 工作表没有行业数据")

    def _pct(values: Any) -> pd.Series:
        return pd.to_numeric(values, errors="coerce") * 100.0

    result = pd.DataFrame(
        {
            "universe": str(universe),
            "industry": data[_HEADER].astype(str).str.strip(),
            "n_firms": pd.to_numeric(data["Number of Firms"], errors="coerce"),
            "beta": pd.to_numeric(data["Beta"], errors="coerce"),
            "cost_of_equity": _pct(data["Cost of Equity"]),
            "cost_of_capital": _pct(data.get("Cost of Capital")),
            "updated_at": _updated_at(raw),
        }
    )
    result = result.dropna(subset=["industry", "cost_of_equity"])
    return result.drop_duplicates(subset=["industry"], keep="last").reset_index(
        drop=True
    )[WACC_COLUMNS]


def parse_growth_sheet(raw: pd.DataFrame) -> pd.DataFrame:
    """解析基本面增速工作表（fundgr.xls 的 Industry Averages 表）。

    Args:
        raw: 无表头原始工作表。

    Returns:
        DataFrame，列：industry、growth_pct（百分数）。

    Raises:
        DataSourceError: 结构不符合预期。
    """
    if raw is None or raw.empty:
        raise DataSourceError("Damodaran 增速工作表为空")
    header_pos = _find_header(raw)
    header = _header_row(raw, header_pos)
    data = raw.iloc[header_pos + 1 :].copy()
    data.columns = header
    data = data[data[_HEADER].astype(str).str.strip() != ""]
    if data.empty:
        raise DataSourceError("Damodaran 增速工作表没有行业数据")
    growth_column = next(
        (name for name in header if name.startswith("Fundamental Growth")),
        None,
    )
    if growth_column is None:
        growth_column = header[4] if len(header) > 4 else None
    if growth_column is None:
        raise DataSourceError("Damodaran 增速工作表缺少 Fundamental Growth 列")
    result = pd.DataFrame(
        {
            "industry": data[_HEADER].astype(str).str.strip(),
            "growth_pct": pd.to_numeric(data[growth_column], errors="coerce") * 100.0,
        }
    )
    result = result.dropna(subset=["industry"]).drop_duplicates(
        subset=["industry"], keep="last"
    )
    return result.reset_index(drop=True)[GROWTH_COLUMNS]


def fetch_damodaran_metrics(
    client: HttpClient,
) -> tuple[pd.DataFrame, dict[str, bytes]]:
    """抓取 Damodaran 行业股权成本（美国 + 新兴市场）与基本面增速并合并。

    Args:
        client: HTTP 客户端。

    Returns:
        (DataFrame, {文件名: 原始字节})。DataFrame 列：universe、industry、
        n_firms、beta、cost_of_equity、cost_of_capital、growth_pct、updated_at。

    Raises:
        DataSourceError: 全部或部分文件抓取/解析失败。
    """
    raw_files: dict[str, bytes] = {}
    frames: list[pd.DataFrame] = []
    errors: list[str] = []
    for universe, url in WACC_URLS.items():
        try:
            content = client.get_bytes(url)
            raw_files[url.rsplit("/", 1)[-1]] = content
            raw = pd.read_excel(BytesIO(content), sheet_name="Industry Averages", header=None)
            frames.append(parse_wacc_sheet(raw, universe))
        except (DataSourceError, ValueError, KeyError) as exc:
            errors.append(f"{universe}: {exc}")
    try:
        content = client.get_bytes(FUNDGR_URL)
        raw_files[FUNDGR_URL.rsplit("/", 1)[-1]] = content
        raw = pd.read_excel(BytesIO(content), sheet_name="Industry Averages", header=None)
        growth = parse_growth_sheet(raw)
    except (DataSourceError, ValueError, KeyError) as exc:
        errors.append(f"growth: {exc}")
        growth = pd.DataFrame(columns=GROWTH_COLUMNS)
    if not frames:
        raise DataSourceError("Damodaran 股权成本抓取失败: " + "; ".join(errors))
    merged = pd.concat(frames, ignore_index=True)
    if not growth.empty:
        merged = merged.merge(growth, on="industry", how="left")
    else:
        merged["growth_pct"] = pd.NA
    return merged.reset_index(drop=True), raw_files


def parse_nasdaq_summary(payload: Mapping[str, Any]) -> dict[str, str]:
    """解析 Nasdaq 个股 summary 的 Sector/Industry 字段。

    Args:
        payload: 接口返回 JSON。

    Returns:
        {"ticker": ..., "sector": ..., "industry": ...}；缺失字段为空串。

    Raises:
        DataSourceError: 结构异常。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("Nasdaq summary 返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError("Nasdaq summary 没有 data")

    def _field(name: str) -> str:
        item = (data.get("summaryData") or {}).get(name) or {}
        return str(item.get("value") or "").strip()

    return {
        "ticker": str(data.get("symbol") or "").strip().upper(),
        "sector": _field("Sector"),
        "industry": _field("Industry"),
    }


def fetch_nasdaq_stock_sector(
    client: HttpClient,
    ticker: str,
) -> dict[str, str]:
    """抓取单只股票的 Sector/Industry。

    Args:
        client: HTTP 客户端。
        ticker: 股票代码。

    Returns:
        {"ticker", "sector", "industry"}；请求失败返回空字段（不抛异常，
        便于批量调用时跳过失败项）。
    """
    url = "https://api.nasdaq.com/api/quote/{symbol}/summary".format(
        symbol=str(ticker).upper()
    )
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nasdaq.com/",
    }
    try:
        payload = None
        if curl_requests is not None:
            try:
                response = curl_requests.get(
                    url,
                    params={"assetclass": "stocks"},
                    impersonate="chrome",
                    timeout=min(client.timeout_seconds, 15.0),
                    headers={
                        **headers,
                        "User-Agent": (
                            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                            "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
                        ),
                    },
                )
                if response.status_code == 200:
                    payload = response.json()
            except Exception:  # noqa: BLE001 - curl_cffi 失败退回 requests
                payload = None
        if payload is None:
            payload = client.get_json(
                url,
                params={"assetclass": "stocks"},
                headers=headers,
            )
        return parse_nasdaq_summary(payload)
    except DataSourceError:
        return {"ticker": str(ticker).upper(), "sector": "", "industry": ""}
