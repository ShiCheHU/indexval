"""蛋卷基金（雪球）指数估值适配器。

功能：
    抓取蛋卷指数估值页的当前估值与历史序列，作为中证官网之外的补充数据源：
    - 当前 PE、PB、ROE、股息率（以及蛋卷自己的历史分位）；
    - 周频 PE/PB/ROE 历史（多数指数可回溯到 2016-12 前后）。

适用场景：
    - 中证官网不提供 PB/ROE，用本适配器补充 A 股指数的 PB/ROE；
    - 创业板、标普500、纳斯达克100、恒生科技等没有中证估值文件的指数；
    - 美股/港股没有“全收益/价格”配对时，股息率只有当前值，历史分位不可用。

数据口径：
    - PE 为蛋卷的滚动市盈率；PB 为市净率；ROE 为小数（0.14 = 14%），
      本适配器统一转换为百分数（14.0）。
    - 股息率字段名为 `yeild`（蛋卷拼写），小数（0.013 = 1.3%），
      本适配器转换为百分数（1.3）。
    - 历史序列为周频左右（约 52 条/年），日期为时间戳。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.danjuan import fetch_danjuan_valuation
    client = HttpClient()
    detail, history, raw = fetch_danjuan_valuation(client, "SH000300")
"""

from __future__ import annotations

from functools import reduce
from typing import Any, Mapping

import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient

DETAIL_URL = "https://danjuanfunds.com/djapi/index_eva/detail/{code}"
HISTORY_URL = "https://danjuanfunds.com/djapi/index_eva/{kind}_history/{code}?day=all"
PAGE_URL = "https://danjuanfunds.com/dj-valuation-table-detail/{code}"
REFERER_TEMPLATE = "https://danjuanfunds.com/dj-valuation-table-detail/{code}"

HISTORY_KEYS = {
    "pe": "index_eva_pe_growths",
    "pb": "index_eva_pb_growths",
    "roe": "index_eva_roe_growths",
}
HISTORY_COLUMNS = {
    "pe": "pe_ttm",
    "pb": "pb",
    "roe": "roe",
}
VALUATION_COLUMNS = ["date", "pe_ttm", "pb", "roe"]


def parse_danjuan_detail(payload: Mapping[str, Any]) -> dict[str, Any]:
    """解析蛋卷指数估值当前值。

    Args:
        payload: `/djapi/index_eva/detail/{code}` 返回的 JSON。

    Returns:
        字典：date、pe、pb、roe_pct、dy_pct、name、pe_percentile、pb_percentile。

    Raises:
        DataSourceError: 返回结构不符合预期或没有 data。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("蛋卷估值返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError(f"蛋卷估值没有 data: {payload.get('message') or payload}")
    timestamp = data.get("ts")
    try:
        value_date = pd.to_datetime(timestamp, unit="ms").normalize()
    except (TypeError, ValueError):
        value_date = pd.NaT
    if pd.isna(value_date) and data.get("date"):
        # 部分返回只有 MM-DD，没有年份；无法可靠还原时留空。
        value_date = pd.NaT

    def _number(key: str, scale: float = 1.0) -> float | None:
        value = data.get(key)
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        return numeric * scale if pd.notna(numeric) else None

    return {
        "date": value_date,
        "name": str(data.get("name", "")),
        "pe": _number("pe"),
        "pb": _number("pb"),
        "roe_pct": _number("roe", 100.0),
        "dy_pct": _number("yeild", 100.0),
        "pe_percentile": _number("pe_percentile", 100.0),
        "pb_percentile": _number("pb_percentile", 100.0),
    }


def parse_danjuan_history(payload: Mapping[str, Any], kind: str) -> pd.DataFrame:
    """解析蛋卷 PE/PB/ROE 历史序列。

    Args:
        payload: 历史接口返回的 JSON。
        kind: `pe`、`pb` 或 `roe`。

    Returns:
        DataFrame，列：date 与 pe_ttm/pb/roe（按 kind）。

    Raises:
        DataSourceError: kind 非法或返回结构异常。
    """
    if kind not in HISTORY_KEYS:
        raise ValueError(f"不支持的蛋卷历史类型: {kind!r}")
    if not isinstance(payload, Mapping):
        raise DataSourceError("蛋卷历史返回不是映射")
    data = payload.get("data")
    if not isinstance(data, Mapping):
        raise DataSourceError(f"蛋卷历史没有 data: {payload.get('message') or payload}")
    rows = data.get(HISTORY_KEYS[kind])
    if rows is None:
        return pd.DataFrame(columns=["date", HISTORY_COLUMNS[kind]])
    if not isinstance(rows, list):
        raise DataSourceError(f"蛋卷历史 {kind} 不是列表")

    column = HISTORY_COLUMNS[kind]
    frame = pd.DataFrame(
        [
            {
                "date": pd.to_datetime(row.get("ts"), unit="ms", errors="coerce"),
                column: pd.to_numeric(row.get(kind), errors="coerce"),
            }
            for row in rows
            if isinstance(row, Mapping)
        ]
    )
    if frame.empty:
        return pd.DataFrame(columns=["date", column])
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["date", column]).drop_duplicates(subset=["date"], keep="last")
    if kind == "roe":
        frame[column] = frame[column] * 100.0
    return frame.sort_values("date").reset_index(drop=True)


def parse_danjuan_valuation(
    detail_payload: Mapping[str, Any],
    history_payloads: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], pd.DataFrame]:
    """把当前估值与 PE/PB/ROE 历史合并。

    Args:
        detail_payload: 当前估值 JSON。
        history_payloads: {"pe": ..., "pb": ..., "roe": ...} 历史 JSON。

    Returns:
        (detail, history)：history 列 date/pe_ttm/pb/roe，按日期升序。

    Raises:
        DataSourceError: 当前估值或历史解析失败。
    """
    detail = parse_danjuan_detail(detail_payload)
    frames = [
        parse_danjuan_history(payload, kind)
        for kind, payload in history_payloads.items()
    ]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return detail, pd.DataFrame(columns=VALUATION_COLUMNS)
    merged = reduce(
        lambda left, right: pd.merge(left, right, on="date", how="outer"),
        frames,
    )
    merged = merged.sort_values("date").drop_duplicates(subset=["date"], keep="last")
    for column in VALUATION_COLUMNS[1:]:
        if column not in merged.columns:
            merged[column] = float("nan")
    return detail, merged.reset_index(drop=True)[VALUATION_COLUMNS]


def fetch_danjuan_valuation(
    client: HttpClient,
    code: str,
) -> tuple[dict[str, Any], pd.DataFrame, dict[str, Any]]:
    """抓取蛋卷当前估值与 PE/PB/ROE 历史。

    蛋卷的接口需要先访问一次估值详情页以取得设备 cookie；本函数用同一个
    HttpClient 会话完成。若页面请求失败但接口仍可访问，会继续尝试。

    Args:
        client: HTTP 客户端（内部 requests.Session 会保留 cookie）。
        code: 蛋卷指数代码，如 SH000300、SZ399006、NDX、HKHSTECH。

    Returns:
        (detail, history, raw)：detail 为当前估值；history 为周频历史；
        raw 含 detail 与三个历史接口的原始 JSON，便于归档。

    Raises:
        DataSourceError: 当前估值或任一历史接口请求/解析失败。
    """
    referer = REFERER_TEMPLATE.format(code=code)
    headers = {"Referer": referer, "Accept": "application/json, text/plain, */*"}
    try:
        client.get_bytes(PAGE_URL.format(code=code), headers={"Referer": referer})
    except DataSourceError:
        # 页面失败不阻断接口；接口若也失败会在下面抛错。
        pass

    detail_payload = client.get_json(DETAIL_URL.format(code=code), headers=headers)
    history_payloads = {
        kind: client.get_json(
            HISTORY_URL.format(kind=kind, code=code),
            headers=headers,
        )
        for kind in ("pe", "pb", "roe")
    }
    detail, history = parse_danjuan_valuation(detail_payload, history_payloads)
    raw = {"detail": detail_payload, "history": history_payloads}
    return detail, history, raw
