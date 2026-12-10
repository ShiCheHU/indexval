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
from io import BytesIO
from typing import Any, Mapping
import re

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


HSI_HSTECH_FACTSHEET_URL = (
    "https://www.hsi.com.hk/static/uploads/contents/zh_hk/dl_centre/"
    "factsheets/hstechc.pdf"
)
CONS_COLUMNS = ["date", "stock_code", "stock_name", "exchange", "industry", "weight"]
INDUSTRY_NAMES = {
    "資訊科技業",
    "非必需性消費",
    "醫療保健業",
    "金融業",
    "工業",
    "公用事業",
    "地產建築業",
    "能源業",
    "原材料業",
    "電訊業",
    "綜合企業",
}


def parse_hsi_constituents(content: bytes) -> pd.DataFrame:
    """解析恒生科技 factsheet PDF 中的成份股与权重。

    Args:
        content: PDF 文件字节。

    Returns:
        DataFrame，列：date、stock_code、stock_name、exchange、weight。

    Raises:
        DataSourceError: PDF 无法解析或找不到成份股表。
    """
    try:
        import pdfplumber  # 延迟导入，未安装时给出明确错误
    except ImportError as exc:  # pragma: no cover - 依赖缺失
        raise DataSourceError(
            "解析 HSI factsheet 需要 pdfplumber，请运行：pip install pdfplumber"
        ) from exc

    try:
        with pdfplumber.open(BytesIO(content)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception as exc:  # pragma: no cover - PDF 解析器异常
        raise DataSourceError(f"HSI factsheet PDF 解析失败: {exc}") from exc

    as_of = date.today()
    match = re.search(r"(\d{4})年(\d{1,2})[^0-9]*(\d{1,2})", text)
    if match:
        try:
            as_of = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass

    rows: list[dict[str, Any]] = []
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if "股票號碼" in stripped and "比重" in stripped:
            in_table = True
            continue
        if not in_table:
            continue
        if stripped.startswith("合共"):
            break
        parts = stripped.split()
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        try:
            weight = float(parts[-1])
        except ValueError:
            continue
        code = parts[0].zfill(4)
        industry_index = next(
            (index for index, token in enumerate(parts[2:], start=2) if token in INDUSTRY_NAMES),
            None,
        )
        name_end = industry_index if industry_index is not None else len(parts) - 1
        name = " ".join(parts[2:name_end]).strip()
        if not name:
            continue
        industry = (
            parts[industry_index]
            if industry_index is not None and industry_index < len(parts) - 1
            else ""
        )
        rows.append(
            {
                "date": as_of,
                "stock_code": code,
                "stock_name": name,
                "exchange": "HK",
                "industry": industry,
                "weight": weight,
            }
        )
    if not rows:
        raise DataSourceError("HSI factsheet 中没有解析到成份股")
    frame = pd.DataFrame(rows)
    return frame.sort_values("weight", ascending=False).reset_index(drop=True)[
        CONS_COLUMNS
    ]


def fetch_hsi_constituents(client: HttpClient) -> tuple[pd.DataFrame, bytes]:
    """下载并解析恒生科技 factsheet 成份股。

    Args:
        client: HTTP 客户端。

    Returns:
        (DataFrame, 原始 PDF 字节)。

    Raises:
        DataSourceError: 下载或解析失败。
    """
    content = client.get_bytes(
        HSI_HSTECH_FACTSHEET_URL,
        headers={"Referer": "https://www.hsi.com.hk/"},
    )
    return parse_hsi_constituents(content), content
