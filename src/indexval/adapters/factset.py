"""FactSet Earnings Insight 周报适配器（标普500 外部估值参考）。

功能：
    抓取 FactSet 每周五发布的 Earnings Insight PDF（免费公开），解析出：
    - 标普500 forward 12 个月 P/E 及其 5 年/10 年均值；
    - 标普500 trailing 12 个月 P/E 及其 5 年/10 年均值；
    - 分析师对当前/下一日历年的盈利与营收增速预期；
    - 下一日历年自下而上（bottom-up）EPS 预期。

说明：
    - PDF 文件名形如 EarningsInsight_120426.pdf（月日年，取周五日期）；
      节假日（如感恩节周）可能不发，因此从最近 N 个周五向前逐个尝试；
    - 报告每周内容会变，解析基于长期稳定的句式（如 “The forward 12-month
      P/E ratio for the S&P 500 is 17.5”），解析失败返回缺失字段而不是抛错；
    - 行业级 forward P/E 只出现在文字叙述中（不全），暂不解析。

用法：
    from indexval.adapters.base import HttpClient
    from indexval.adapters.factset import fetch_latest_earnings_insight
    client = HttpClient()
    result, content, url = fetch_latest_earnings_insight(client)
"""

from __future__ import annotations

import io
import re
from datetime import date, timedelta
from typing import Any, Mapping

import pdfplumber

from indexval.adapters.base import DataSourceError, HttpClient

FACTSET_URL = (
    "https://advantage.factset.com/hubfs/Website/Resources%20Section/"
    "Research%20Desk/Earnings%20Insight/EarningsInsight_{month:02d}{day:02d}{yy:02d}.pdf"
)

_DATE_PATTERN = re.compile(r"\b([A-Z][a-z]+ \d{1,2}, \d{4})\b")
_NUMBER = r"(\d+(?:\.\d+)?)"
_FORWARD_PE = re.compile(
    r"forward 12-month P/E ratio for the S&P 500 is " + _NUMBER
)
_TRAILING_PE = re.compile(r"trailing 12-month P/E ratio is " + _NUMBER)
_AVG_5Y = re.compile(r"5-year average (?:\(|of )" + _NUMBER)
_AVG_10Y = re.compile(r"10-year average (?:\(|of )" + _NUMBER)
_CY_GROWTH = re.compile(
    r"For CY (\d{4}), analysts are projecting earnings growth of " + _NUMBER
    + r"% and revenue growth of " + _NUMBER + r"%"
)
_BOTTOM_UP_EPS = re.compile(
    r"bottom-up EPS estimate for the S&P 500[^$]*?is \$(\d[\d,]*\.?\d*)"
)


def candidate_urls(today: date, weeks_back: int = 10) -> list[str]:
    """生成最近若干个周五对应的 PDF 候选地址（从最新开始）。

    Args:
        today: 今天日期。
        weeks_back: 向前回看的周数。

    Returns:
        URL 列表（不包含今天之后或今天自身的周五）。
    """
    result: list[str] = []
    day = today - timedelta(days=1)
    while len(result) < weeks_back:
        if day.weekday() == 4:  # 周五
            result.append(
                FACTSET_URL.format(month=day.month, day=day.day, yy=day.year % 100)
            )
        day -= timedelta(days=1)
    return result


def _float(match: re.Match[str] | None) -> float | None:
    """把正则匹配转换为浮点数。

    Args:
        match: 正则匹配对象。

    Returns:
        float；无匹配返回 None。
    """
    if match is None:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_earnings_insight(text: str, filename: str | None = None) -> dict[str, Any]:
    """解析 Earnings Insight PDF 全文。

    Args:
        text: pdfplumber 提取的全文（含换行，会被归一化）。
        filename: 可选文件名（EarningsInsight_MMDDYY.pdf），用于兜底解析日期。

    Returns:
        字典：
        - report_date: date | None
        - forward_pe / forward_pe_5y_avg / forward_pe_10y_avg
        - trailing_pe / trailing_pe_5y_avg / trailing_pe_10y_avg
        - cy_growth: {CY: {"earnings_growth": %, "revenue_growth": %}}
        - bottom_up_eps_next_cy: float | None（下一日历年 EPS 预期）
    """
    normalized = re.sub(r"\s+", " ", text or "")
    result: dict[str, Any] = {
        "report_date": None,
        "forward_pe": None,
        "forward_pe_5y_avg": None,
        "forward_pe_10y_avg": None,
        "trailing_pe": None,
        "trailing_pe_5y_avg": None,
        "trailing_pe_10y_avg": None,
        "cy_growth": {},
        "bottom_up_eps_next_cy": None,
    }
    date_match = _DATE_PATTERN.search(normalized)
    if date_match:
        stamp = pd_date(date_match.group(1))
        if stamp is not None:
            result["report_date"] = stamp
    if result["report_date"] is None and filename:
        match = re.search(r"EarningsInsight_(\d{2})(\d{2})(\d{2})\.pdf", filename)
        if match:
            try:
                result["report_date"] = date(
                    2000 + int(match.group(3)), int(match.group(1)), int(match.group(2))
                )
            except ValueError:
                pass

    forward = _FORWARD_PE.search(normalized)
    result["forward_pe"] = _float(forward)
    if forward:
        tail = normalized[forward.end() : forward.end() + 320]
        result["forward_pe_5y_avg"] = _float(_AVG_5Y.search(tail))
        result["forward_pe_10y_avg"] = _float(_AVG_10Y.search(tail))

    trailing = _TRAILING_PE.search(normalized)
    result["trailing_pe"] = _float(trailing)
    if trailing:
        tail = normalized[trailing.end() : trailing.end() + 320]
        result["trailing_pe_5y_avg"] = _float(_AVG_5Y.search(tail))
        result["trailing_pe_10y_avg"] = _float(_AVG_10Y.search(tail))

    for match in _CY_GROWTH.finditer(normalized):
        result["cy_growth"][f"CY{match.group(1)}"] = {
            "earnings_growth": float(match.group(2)),
            "revenue_growth": float(match.group(3)),
        }

    result["bottom_up_eps_next_cy"] = _float(_BOTTOM_UP_EPS.search(normalized))
    return result


def pd_date(value: str) -> date | None:
    """解析 'December 4, 2026' 形式的日期。

    Args:
        value: 日期文本。

    Returns:
        date；解析失败返回 None。
    """
    try:
        import pandas as pd

        stamp = pd.to_datetime(value, errors="coerce")
        return stamp.date() if pd.notna(stamp) else None
    except (ImportError, ValueError):  # pragma: no cover - 防御性分支
        return None


def parse_earnings_insight_pdf(content: bytes, filename: str | None = None) -> dict[str, Any]:
    """解析 Earnings Insight PDF 文件字节。

    Args:
        content: PDF 字节。
        filename: 可选文件名，用于兜底解析日期。

    Returns:
        同 parse_earnings_insight。

    Raises:
        DataSourceError: PDF 无法解析。
    """
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception as exc:  # pdfplumber 异常类型随版本变化
        raise DataSourceError(f"FactSet PDF 解析失败: {exc}") from exc
    return parse_earnings_insight(text, filename=filename)


def fetch_latest_earnings_insight(
    client: HttpClient,
    today: date | None = None,
    weeks_back: int = 10,
) -> tuple[dict[str, Any], bytes, str]:
    """抓取最近一期 FactSet Earnings Insight 并解析。

    Args:
        client: HTTP 客户端。
        today: 今天日期；None 使用系统日期。
        weeks_back: 向前回看的周数。

    Returns:
        (解析结果, PDF 字节, 成功 URL)。

    Raises:
        DataSourceError: 所有候选地址均失败。
    """
    reference = today or date.today()
    last_error: Exception | None = None
    for url in candidate_urls(reference, weeks_back=weeks_back):
        try:
            content = client.get_bytes(url)
        except DataSourceError as exc:
            last_error = exc
            continue
        if content[:5] != b"%PDF-":
            last_error = DataSourceError(f"响应不是 PDF: {url}")
            continue
        filename = url.rsplit("/", 1)[-1]
        return parse_earnings_insight_pdf(content, filename=filename), content, url
    raise DataSourceError(
        f"FactSet 周报抓取失败（最近 {weeks_back} 周均无报告）: {last_error}"
    )


def factset_db_rows(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """把解析结果转换为 external_valuation 表的行。

    Args:
        result: parse_earnings_insight 的结果。

    Returns:
        行字典列表，字段 source/name/label/value/as_of。
    """
    as_of = result.get("report_date")
    rows: list[dict[str, Any]] = []

    def add(name: str, label: str, value: Any) -> None:
        if value is not None:
            rows.append(
                {"source": "factset", "name": name, "label": label, "value": value, "as_of": as_of}
            )

    add("sp500_forward_pe", "标普500 未来12个月PE", result.get("forward_pe"))
    add("sp500_forward_pe_5y_avg", "未来12个月PE·5年均值", result.get("forward_pe_5y_avg"))
    add("sp500_forward_pe_10y_avg", "未来12个月PE·10年均值", result.get("forward_pe_10y_avg"))
    add("sp500_trailing_pe", "标普500 过去12个月PE", result.get("trailing_pe"))
    add("sp500_trailing_pe_5y_avg", "过去12个月PE·5年均值", result.get("trailing_pe_5y_avg"))
    add("sp500_trailing_pe_10y_avg", "过去12个月PE·10年均值", result.get("trailing_pe_10y_avg"))
    add(
        "sp500_bottom_up_eps_next_cy",
        "下一日历年自下而上EPS预期",
        result.get("bottom_up_eps_next_cy"),
    )
    for cy, values in sorted((result.get("cy_growth") or {}).items()):
        add(
            f"sp500_earnings_growth_{cy}",
            f"{cy} 分析师盈利增速预期(%)",
            values.get("earnings_growth"),
        )
        add(
            f"sp500_revenue_growth_{cy}",
            f"{cy} 分析师营收增速预期(%)",
            values.get("revenue_growth"),
        )
    return rows
