"""美股红利 ETF 估值快照适配器。

功能：
    抓取 5 只美股红利 ETF 发行商页面的**当前**估值快照（PE、PB、股息率等）：
    - SPYD、SDY：SSGA（SPDR）官网基金页；
    - SCHD：Schwab Asset Management 基金页；
    - DVY：iShares 官网基金页；
    - NOBL：ProShares 官网被 Cloudflare 拦截，改用 Robinhood 基金页的
      P/E 与股息率快照（无 PB）。

说明：
    - 发行商页面只提供“当前快照”，没有历史 PE/PB 序列；因此这些 ETF
      不能计算历史分位、格雷厄姆合理 PE 和综合温度，只展示快照估值。
    - 部分页面需要浏览器 TLS 指纹（Schwab 对普通 requests 返回 403），
      优先用 curl_cffi 模拟 Chrome，失败后退回 requests。
    - 各发行商口径略有差异：PE 为发行商加权调和平均（通常为 trailing），
      股息率优先用 TTM/分布收益率（distributions / price），SEC yield 另列。

用法：
    from indexval.adapters.etf import fetch_etf_snapshot
    snapshot = fetch_etf_snapshot("SCHD")
    snapshot["pe"], snapshot["pb"], snapshot["dividend_yield_pct"]
"""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import date, datetime
from typing import Any

import pandas as pd
import requests

try:  # curl_cffi 模拟浏览器 TLS 指纹，绕开发行商站点的普通客户端 403
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover - 依赖缺失时退回 requests
    curl_requests = None

from indexval.adapters.base import DataSourceError

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

SSGA_URLS = {
    "SPYD": "https://www.ssga.com/us/en/intermediary/etfs/"
    "spdr-portfolio-sp-500-high-dividend-etf-spyd",
    "SDY": "https://www.ssga.com/us/en/intermediary/etfs/spdr-sp-dividend-etf-sdy",
}
SCHWAB_URLS = {
    "SCHD": "https://www.schwabassetmanagement.com/products/schd",
}
ISHARES_URLS = {
    "DVY": "https://www.ishares.com/us/products/239500/ishares-select-dividend-etf",
}
ROBINHOOD_URLS = {
    "NOBL": "https://robinhood.com/us/en/stocks/NOBL/",
}

SNAPSHOT_FIELDS = [
    "pe",
    "pb",
    "dividend_yield_pct",
    "sec_yield_pct",
    "eps_growth_pct",
    "expense_pct",
    "roe_pct",
]


def _get_text(url: str, timeout: float = 25.0) -> str:
    """下载页面文本：优先 curl_cffi（Chrome 指纹），失败退回 requests。

    Args:
        url: 页面地址。
        timeout: 超时秒数。

    Returns:
        HTML 文本。

    Raises:
        DataSourceError: 两种通道都失败。
    """
    if curl_requests is not None:
        try:
            response = curl_requests.get(
                url,
                impersonate="chrome",
                timeout=timeout,
                headers={"User-Agent": _UA},
            )
            if response.status_code == 200 and response.text:
                return response.text
        except Exception:  # noqa: BLE001 - curl_cffi 异常类型随版本变化
            pass
    try:
        response = requests.get(url, timeout=timeout, headers={"User-Agent": _UA})
        response.raise_for_status()
        return response.text
    except requests.RequestException as exc:
        raise DataSourceError(f"ETF 快照页面下载失败 {url}: {exc}") from exc


def _clean_cell(raw: str) -> str:
    """清洗表格单元格：去掉 info 提示块、标签与多余空白。

    Args:
        raw: 原始 HTML 片段。

    Returns:
        纯文本。
    """
    raw = raw.split('<span class="info"')[0]
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html_lib.unescape(text).replace("﻿", "")
    return re.sub(r"\s+", " ", text).strip()


def _num(value: Any) -> float | None:
    """把带 % / $ / 逗号的文本转为浮点数。

    Args:
        value: 文本或数字。

    Returns:
        float；无法解析返回 None。
    """
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("$", "").replace("%", "")
    text = text.replace("+", "")
    try:
        return float(text)
    except ValueError:
        return None


def _parse_date(text: str | None) -> date | None:
    """解析多种英文日期格式（Dec 17 2026 / Dec 17, 2026 / 11/30/2026 / 2026-12-20）。

    Args:
        text: 日期文本。

    Returns:
        date；无法解析返回 None。
    """
    if not text:
        return None
    value = str(text).strip()
    for fmt in ("%b %d %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_ssga_page(text: str) -> dict[str, Any]:
    """解析 SSGA（SPDR）基金页的估值快照。

    Args:
        text: 基金页 HTML。

    Returns:
        含 pe、pb、dividend_yield_pct、sec_yield_pct、eps_growth_pct、
        expense_pct、as_of、source 的字典。

    Raises:
        DataSourceError: 页面里没有任何可识别的指标行。
    """
    rows = re.findall(
        r'<th[^>]*class="label"[^>]*>(.*?)</th>\s*'
        r'<td[^>]*class="data"[^>]*>(.*?)</td>',
        text,
        re.S,
    )
    if not rows:
        raise DataSourceError("SSGA 页面找不到指标表格")
    metrics: dict[str, str] = {}
    for raw_label, raw_value in rows:
        label = _clean_cell(raw_label)
        if label and label not in metrics:
            metrics[label] = _clean_cell(raw_value)
    as_of_match = re.search(
        r"Fund Characteristics.*?as of\s+([A-Za-z]{3,9} \d{1,2},? \d{4})",
        text,
        re.S,
    )
    result: dict[str, Any] = {
        "pe": _num(metrics.get("Price/Earnings")),
        "pb": _num(metrics.get("Price/Book Ratio")),
        "dividend_yield_pct": _num(
            metrics.get("Fund Distribution Yield")
            or metrics.get("Index Dividend Yield")
        ),
        "sec_yield_pct": _num(metrics.get("30 Day SEC Yield")),
        "eps_growth_pct": _num(metrics.get("Est. 3-5 Year EPS Growth")),
        "expense_pct": _num(metrics.get("Gross Expense Ratio")),
        "roe_pct": None,
        "as_of": _parse_date(as_of_match.group(1)) if as_of_match else None,
        "source": "ssga",
    }
    return result


def parse_schwab_page(text: str) -> dict[str, Any]:
    """解析 Schwab 基金页的估值快照（SCHD）。

    Args:
        text: 基金页 HTML。

    Returns:
        同 parse_ssga_page。

    Raises:
        DataSourceError: 页面里找不到 P/E 行。
    """
    rows = re.findall(r"<tr[^>]*>\s*<th[^>]*>(.*?)</th>(.*?)</tr>", text, re.S)
    result: dict[str, Any] = {field: None for field in SNAPSHOT_FIELDS}
    result["as_of"] = None
    result["source"] = "schwab"
    found_pe = False
    for raw_label, rest in rows:
        label_html = raw_label
        label = re.sub(r"<[^>]+>", " ", label_html)
        label = re.sub(r"\s+", " ", html_lib.unescape(label)).strip()
        cells = [
            _clean_cell(cell)
            for cell in re.findall(r"<td[^>]*>(.*?)</td>", rest, re.S)
        ]
        values = [cell for cell in cells if cell]
        if not values:
            continue
        value = values[-1]
        date_match = re.search(r"As of\s+(\d{1,2}/\d{1,2}/\d{4})", label)
        if label.startswith("Price to Earnings Ratio"):
            result["pe"] = _num(value)
            if date_match:
                result["as_of"] = _parse_date(date_match.group(1))
            found_pe = True
        elif label.startswith("Price to Book Ratio"):
            result["pb"] = _num(value)
        elif label.startswith("Return on Equity"):
            result["roe_pct"] = _num(value)
        elif label.startswith("Distribution Yield"):
            result["dividend_yield_pct"] = _num(value)
        elif label.startswith("SEC Yield"):
            result["sec_yield_pct"] = _num(value)
        elif label.startswith("Total Expense Ratio"):
            result["expense_pct"] = _num(value)
    if not found_pe:
        raise DataSourceError("Schwab 页面找不到 Price to Earnings Ratio 行")
    return result


def parse_ishares_page(text: str) -> dict[str, Any]:
    """解析 iShares 基金页的估值快照（DVY）。

    Args:
        text: 基金页 HTML（内嵌 HTML 转义过的 JSON）。

    Returns:
        同 parse_ssga_page。

    Raises:
        DataSourceError: 页面里找不到 P/E 字段。
    """
    unescaped = html_lib.unescape(text)

    def _field_block(key: str) -> str:
        index = unescaped.find(f'"{key}":{{')
        if index < 0:
            return ""
        return unescaped[index : index + 1200]

    def _field_value(block: str) -> str | None:
        match = re.search(r'"formattedValue":"([^"]+)"', block)
        return match.group(1) if match else None

    pe_block = _field_block("priceEarnings")
    pb_block = _field_block("priceBook")
    pe = _num(_field_value(pe_block)) if pe_block else None
    if pe is None:
        raise DataSourceError("iShares 页面找不到 P/E 字段")
    as_of_match = re.search(r'"formattedAsOfDate":"([^"]+)"', pe_block)
    yield_12m = re.search(
        r'"name":"12m Trailing Yield as of","value":"([\d.]+)%"', unescaped
    )
    sec_yield = re.search(
        r'"name":"30 Day SEC Yield as of","value":"([\d.]+)%"', unescaped
    )
    expense = re.search(
        r'"name":"Expense Ratio:","value":"([\d.]+)"', unescaped
    )
    return {
        "pe": pe,
        "pb": _num(_field_value(pb_block)) if pb_block else None,
        "dividend_yield_pct": _num(yield_12m.group(1)) if yield_12m else None,
        "sec_yield_pct": _num(sec_yield.group(1)) if sec_yield else None,
        "eps_growth_pct": None,
        "expense_pct": _num(expense.group(1)) if expense else None,
        "roe_pct": None,
        "as_of": _parse_date(as_of_match.group(1)) if as_of_match else None,
        "source": "ishares",
    }


def parse_robinhood_page(text: str) -> dict[str, Any]:
    """解析 Robinhood 基金页的估值快照（NOBL 的替代来源）。

    Args:
        text: 基金页 HTML。

    Returns:
        同 parse_ssga_page（无 PB）。

    Raises:
        DataSourceError: 页面里找不到 P/E 描述。
    """
    plain = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
    pe_match = re.search(r"price-to-earnings \(P/E\) ratio of ([\d.]+)", plain)
    if pe_match is None:
        raise DataSourceError("Robinhood 页面找不到 P/E 描述")
    yield_match = re.search(r"dividend yield of ([\d.]+)%", plain)
    date_match = re.search(r"\bOn (\d{4}-\d{2}-\d{2}),", plain)
    return {
        "pe": _num(pe_match.group(1)),
        "pb": None,
        "dividend_yield_pct": _num(yield_match.group(1)) if yield_match else None,
        "sec_yield_pct": None,
        "eps_growth_pct": None,
        "expense_pct": None,
        "roe_pct": None,
        "as_of": _parse_date(date_match.group(1)) if date_match else None,
        "source": "robinhood",
    }


def fetch_etf_snapshot(symbol: str, timeout: float = 25.0) -> dict[str, Any]:
    """按代码抓取美股红利 ETF 的估值快照。

    Args:
        symbol: ETF 代码（SPYD/SDY/SCHD/DVY/NOBL）。
        timeout: 下载超时秒数。

    Returns:
        标准化快照字典：ticker、pe、pb、dividend_yield_pct、sec_yield_pct、
        eps_growth_pct、expense_pct、roe_pct、as_of、source。

    Raises:
        DataSourceError: 不支持的代码或页面抓取/解析失败。
    """
    code = str(symbol).upper()
    if code in SSGA_URLS:
        parsed = parse_ssga_page(_get_text(SSGA_URLS[code], timeout))
    elif code in SCHWAB_URLS:
        parsed = parse_schwab_page(_get_text(SCHWAB_URLS[code], timeout))
    elif code in ISHARES_URLS:
        parsed = parse_ishares_page(_get_text(ISHARES_URLS[code], timeout))
    elif code in ROBINHOOD_URLS:
        parsed = parse_robinhood_page(_get_text(ROBINHOOD_URLS[code], timeout))
    else:
        raise DataSourceError(f"不支持的 ETF 代码: {symbol}")
    parsed["ticker"] = code
    return parsed


WISESHEETS_URL = "https://www.wisesheets.io/{symbol}/dividend-history"


def parse_wisesheets_dividends(text: str) -> pd.DataFrame:
    """解析 Wisesheets 分红历史页内嵌的分红数组（dividendData.historical）。

    Args:
        text: 页面 HTML（可能含 HTML 转义字符）。

    Returns:
        DataFrame，列：date（除息日）、dividend（拆分调整后的每股分红，
        与复权价格序列一致）、raw_dividend（当时公告的原始金额）。

    Raises:
        DataSourceError: 页面里找不到分红历史数据或结构异常。
    """
    unescaped = html_lib.unescape(text)
    anchor = unescaped.find('"dividendData"')
    if anchor < 0:
        raise DataSourceError("Wisesheets 页面找不到 dividendData")
    start_key = '"historical":['
    start = unescaped.find(start_key, anchor)
    if start < 0:
        raise DataSourceError("Wisesheets 页面找不到 historical 数组")
    start += len(start_key) - 1  # 指向 '['
    depth = 0
    end = -1
    for position in range(start, len(unescaped)):
        char = unescaped[position]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                end = position + 1
                break
    if end < 0:
        raise DataSourceError("Wisesheets 分红数组括号不匹配")
    try:
        rows = json.loads(unescaped[start:end])
    except json.JSONDecodeError as exc:
        raise DataSourceError(f"Wisesheets 分红数组解析失败: {exc}") from exc
    if not isinstance(rows, list) or not rows:
        raise DataSourceError("Wisesheets 分红数组为空")
    records = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("date"):
            continue
        amount = row.get("adjDividend")
        if amount is None:
            amount = row.get("dividend")
        records.append(
            {
                "date": row["date"],
                "dividend": amount,
                "raw_dividend": row.get("dividend"),
            }
        )
    frame = pd.DataFrame(records)
    if frame.empty:
        raise DataSourceError("Wisesheets 分红数组没有有效行")
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["dividend"] = pd.to_numeric(frame["dividend"], errors="coerce")
    frame["raw_dividend"] = pd.to_numeric(frame["raw_dividend"], errors="coerce")
    frame = frame.dropna(subset=["date", "dividend"]).sort_values("date")
    return frame.reset_index(drop=True)[["date", "dividend", "raw_dividend"]]


def fetch_etf_dividends(symbol: str, timeout: float = 25.0) -> pd.DataFrame:
    """抓取美股 ETF 的拆分调整后分红历史（Wisesheets）。

    Args:
        symbol: ETF 代码（SPYD/SDY/NOBL/SCHD/DVY）。
        timeout: 下载超时秒数。

    Returns:
        DataFrame，列：date、dividend、raw_dividend。

    Raises:
        DataSourceError: 下载或解析失败。
    """
    code = str(symbol).upper()
    text = _get_text(WISESHEETS_URL.format(symbol=code), timeout)
    return parse_wisesheets_dividends(text)
