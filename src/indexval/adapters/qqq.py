"""Invesco QQQ 持仓适配器。

功能：
    获取 Invesco QQQ 的完整持仓（106 只左右），用于纳斯达克100 的月频估值。
    Invesco 的 dng-api 对普通 HTTP 客户端返回 406（疑似地区/反爬），但用本机
    Chrome headless 可以正常打开；因此本适配器先尝试 HTTP，失败后回退到
    `Chrome --headless --dump-dom` 读取 JSON。

数据字段：
    ticker、issuerName、units、percentageOfTotalNetAssets、securityTypeName、
    currency、cusip。权重为基金净资产占比（%）。

用法：
    from indexval.adapters.qqq import fetch_qqq_holdings
    frame, raw = fetch_qqq_holdings()
    # frame: date、ticker、issuer_name、units、weight_pct、security_type、currency
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date
from typing import Any, Mapping

import pandas as pd
import requests

try:  # curl_cffi 可模拟 Chrome 的 TLS 指纹，绕开 Invesco 的普通客户端 406
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover - 依赖缺失时退回 requests/Chrome
    curl_requests = None

from indexval.adapters.base import DataSourceError

QQQ_HOLDINGS_URL = (
    "https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/"
    "holdings/fund?idType=ticker&interval=monthly&productType=ETF"
)

HOLDINGS_COLUMNS = [
    "date",
    "ticker",
    "issuer_name",
    "units",
    "weight_pct",
    "security_type",
    "currency",
]


def parse_qqq_holdings(payload: Mapping[str, Any]) -> pd.DataFrame:
    """解析 Invesco QQQ 持仓 JSON。

    Args:
        payload: 接口返回的 JSON，包含 effectiveDate 与 holdings 列表。

    Returns:
        DataFrame，列：date、ticker、issuer_name、units、weight_pct、
        security_type、currency。

    Raises:
        DataSourceError: 结构不符合预期。
    """
    if not isinstance(payload, Mapping):
        raise DataSourceError("QQQ 持仓返回不是映射")
    rows = payload.get("holdings")
    if not isinstance(rows, list):
        raise DataSourceError("QQQ 持仓缺少 holdings 列表")
    effective = payload.get("effectiveDate")
    try:
        holding_date = pd.Timestamp(effective).date()
    except (TypeError, ValueError):
        holding_date = date.today()
    frame = pd.DataFrame(
        [
            {
                "date": holding_date,
                "ticker": str(row.get("ticker", "")).strip(),
                "issuer_name": str(row.get("issuerName", "")).strip(),
                "units": pd.to_numeric(row.get("units"), errors="coerce"),
                "weight_pct": pd.to_numeric(
                    row.get("percentageOfTotalNetAssets"), errors="coerce"
                ),
                "security_type": str(row.get("securityTypeName", "")).strip(),
                "currency": str(row.get("currency", "")).strip(),
            }
            for row in rows
            if isinstance(row, Mapping) and row.get("ticker")
        ]
    )
    if frame.empty:
        return pd.DataFrame(columns=HOLDINGS_COLUMNS)
    frame = frame.dropna(subset=["ticker"]).sort_values("weight_pct", ascending=False)
    return frame.reset_index(drop=True)[HOLDINGS_COLUMNS]


def find_chrome() -> str | None:
    """查找本机 Chrome 可执行文件。

    Returns:
        Chrome 路径；找不到返回 None。
    """
    env_path = os.environ.get("CHROME_PATH")
    if env_path and os.path.exists(env_path):
        return env_path
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _extract_json_from_dom(text: str) -> Mapping[str, Any]:
    """从 Chrome `--dump-dom` 输出中提取 JSON。

    Args:
        text: DOM/HTML 文本。

    Returns:
        解析后的 JSON 对象。

    Raises:
        DataSourceError: 找不到合法 JSON。
    """
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise DataSourceError("Chrome 输出中找不到 JSON")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise DataSourceError(f"Chrome 输出 JSON 解析失败: {exc}") from exc


def _fetch_via_chrome(url: str, chrome_path: str | None = None, timeout: int = 90) -> Mapping[str, Any]:
    """用 Chrome headless 打开 API URL 并解析 JSON。

    Args:
        url: API 地址。
        chrome_path: Chrome 路径；None 自动查找。
        timeout: 子进程超时（秒）。

    Returns:
        JSON 对象。

    Raises:
        DataSourceError: Chrome 不可用、超时或解析失败。
    """
    chrome = chrome_path or find_chrome()
    if not chrome:
        raise DataSourceError("找不到 Chrome，可通过 CHROME_PATH 指定")
    command = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--dump-dom",
        url,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DataSourceError(f"Chrome headless 调用失败: {exc}") from exc
    if result.returncode != 0 and not result.stdout:
        raise DataSourceError(
            f"Chrome headless 返回码 {result.returncode}: {result.stderr[:200]}"
        )
    return _extract_json_from_dom(result.stdout)


def fetch_qqq_holdings(
    timeout_seconds: int = 30,
    chrome_path: str | None = None,
    prefer_http: bool = True,
) -> tuple[pd.DataFrame, Mapping[str, Any]]:
    """获取 QQQ 完整持仓。

    先尝试普通 HTTP；若被 406/网络错误阻断，则回退 Chrome headless。

    Args:
        timeout_seconds: HTTP 超时（秒）。
        chrome_path: Chrome 路径；None 自动查找。
        prefer_http: 是否先尝试普通 HTTP。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列见 HOLDINGS_COLUMNS。

    Raises:
        DataSourceError: HTTP 与 Chrome 均失败。
    """
    payload: Mapping[str, Any] | None = None
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.invesco.com/qqq-etf/en/about.html",
    }
    if prefer_http and curl_requests is not None:
        try:
            response = curl_requests.get(
                QQQ_HOLDINGS_URL,
                impersonate="chrome",
                timeout=timeout_seconds,
                headers=headers,
            )
            if response.status_code == 200:
                payload = response.json()
        except Exception:  # noqa: BLE001 - curl_cffi 的异常类型随版本变化
            payload = None
    if payload is None and prefer_http:
        try:
            response = requests.get(
                QQQ_HOLDINGS_URL,
                timeout=timeout_seconds,
                headers={"User-Agent": "Mozilla/5.0", **headers},
            )
            if response.status_code == 200:
                payload = response.json()
        except (requests.RequestException, ValueError):
            payload = None
    if payload is None:
        payload = _fetch_via_chrome(QQQ_HOLDINGS_URL, chrome_path=chrome_path)
    return parse_qqq_holdings(payload), payload
