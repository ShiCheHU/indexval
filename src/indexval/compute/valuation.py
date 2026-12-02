"""估值聚合计算。

功能：
    把成分股或指数层面的市值、盈利、净资产、分红聚合成 PE、PB、股息率、ROE，
    以及盈利收益率、股债性价比（ERP）等派生指标。

约定：
    - 输入可以是等长的 list / numpy array / pandas Series。Series 之间按索引对齐。
    - 市值、盈利、净资产、分红的单位必须一致（例如都为“亿元”）。
    - 收益率、股息率、ROE、ERP 默认以“百分数”返回（例如 12.5 表示 12.5%）。
    - 负利润：aggregate_pe 默认保留负利润参与汇总；PE 为负或分母非正时返回 nan。

用法：
    from indexval.compute.valuation import aggregate_pe, earnings_yield_pct, erp
    pe = aggregate_pe(market_caps, net_profits)
    ey = earnings_yield_pct(pe)
    spread = erp(ey, 1.8, mode="difference")
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _to_numeric_pair(a: Any, b: Any) -> tuple[pd.Series, pd.Series]:
    """把两个输入转换为可对齐的数值 Series。

    Args:
        a: 第一个序列（list/array/Series）。
        b: 第二个序列（list/array/Series）。

    Returns:
        (sa, sb): 对齐后的数值 Series，已去除任一侧缺失的样本。

    Raises:
        ValueError: 长度不一致。
    """
    sa = a if isinstance(a, pd.Series) else pd.Series(a)
    sb = b if isinstance(b, pd.Series) else pd.Series(b)
    sa = pd.to_numeric(sa, errors="coerce")
    sb = pd.to_numeric(sb, errors="coerce")
    if isinstance(a, pd.Series) and isinstance(b, pd.Series):
        sa, sb = sa.align(sb, join="inner")
    elif len(sa) != len(sb):
        raise ValueError(f"输入长度不一致: {len(sa)} != {len(sb)}")
    else:
        sb = pd.Series(sb.to_numpy(), index=sa.index)
    frame = pd.DataFrame({"a": sa, "b": sb}).dropna()
    return frame["a"], frame["b"]


def _result(value: float, like: Any) -> float | pd.Series:
    """按输入类型包装标量或 Series 结果。

    Args:
        value: 标量结果。
        like: 原始输入，用于判断是否返回 Series。

    Returns:
        标量或 Series。
    """
    if isinstance(like, pd.Series):
        return pd.Series(value, index=like.index)
    return float(value)


def ttm_from_cumulative(annual: float, ytd_current: float, ytd_prior: float) -> float:
    """由年报与两期累计数计算 TTM。

    公式：TTM = 最近年报 + 本期累计 - 上年同期累计。

    Args:
        annual: 最近一个完整年度的数值。
        ytd_current: 本期累计数值（如中报、三季报）。
        ytd_prior: 上年同期累计数值。

    Returns:
        TTM 数值；任一输入缺失时返回 nan。
    """
    values = [annual, ytd_current, ytd_prior]
    if any(v is None or not np.isfinite(v) for v in values):
        return float("nan")
    return float(annual + ytd_current - ytd_prior)


def aggregate_pe(
    market_caps: Any,
    earnings: Any,
    include_negative: bool = True,
) -> float:
    """聚合计算指数 PE。

    公式：PE = Σ市值 / Σ净利润。

    Args:
        market_caps: 各成分市值。
        earnings: 各成分归母净利润（TTM）。
        include_negative: True 时保留负利润参与汇总（PE 可能失真或为负）；
            False 时剔除净利润 <= 0 的成分。默认 True。

    Returns:
        PE 倍数；总盈利 <= 0 或无有效样本时返回 nan。
    """
    caps, profits = _to_numeric_pair(market_caps, earnings)
    caps = caps[caps > 0]
    profits = profits.loc[caps.index]
    if not include_negative:
        keep = profits > 0
        caps, profits = caps[keep], profits[keep]
    if caps.empty:
        return float("nan")
    total_profit = float(profits.sum())
    if total_profit <= 0:
        return float("nan")
    return float(caps.sum() / total_profit)


def aggregate_pb(market_caps: Any, book_values: Any) -> float:
    """聚合计算指数 PB。

    公式：PB = Σ市值 / Σ归母净资产。

    Args:
        market_caps: 各成分市值。
        book_values: 各成分归母净资产（最新报告期）。

    Returns:
        PB 倍数；净资产合计 <= 0 或无有效样本时返回 nan。
    """
    caps, equity = _to_numeric_pair(market_caps, book_values)
    caps = caps[caps > 0]
    equity = equity.loc[caps.index]
    if caps.empty or float(equity.sum()) <= 0:
        return float("nan")
    return float(caps.sum() / equity.sum())


def aggregate_dividend_yield(dividends: Any, market_caps: Any) -> float:
    """聚合计算指数股息率（百分数）。

    公式：股息率 = Σ最近 12 个月现金分红 / Σ市值 × 100。

    Args:
        dividends: 各成分最近 12 个月现金分红。
        market_caps: 各成分市值。

    Returns:
        股息率百分数；无有效样本时返回 nan。
    """
    divs, caps = _to_numeric_pair(dividends, market_caps)
    caps = caps[caps > 0]
    divs = divs.loc[caps.index].clip(lower=0)
    if caps.empty or float(caps.sum()) <= 0:
        return float("nan")
    return float(divs.sum() / caps.sum() * 100.0)


def aggregate_roe(profits: Any, equities: Any) -> float:
    """聚合计算指数 ROE（百分数）。

    公式：ROE = Σ归母净利润TTM / Σ平均归母净资产 × 100。
    调用方应保证 equities 是期初期末平均值；本函数不做平均。

    Args:
        profits: 各成分归母净利润（TTM）。
        equities: 各成分平均归母净资产。

    Returns:
        ROE 百分数；净资产合计 <= 0 或无有效样本时返回 nan。
    """
    p, e = _to_numeric_pair(profits, equities)
    e = e[e > 0]
    p = p.loc[e.index]
    if e.empty:
        return float("nan")
    return float(p.sum() / e.sum() * 100.0)


def earnings_yield_pct(pe: Any) -> float | pd.Series:
    """由 PE 计算盈利收益率（百分数）。

    公式：盈利收益率 = 1 / PE × 100。

    Args:
        pe: PE 倍数，标量或 Series。

    Returns:
        盈利收益率百分数；PE <= 0 时为 nan。
    """
    if isinstance(pe, pd.Series):
        series = pd.to_numeric(pe, errors="coerce").astype(float)
        return (100.0 / series.where(series > 0)).rename("earnings_yield_pct")
    value = float(pe)
    if not np.isfinite(value) or value <= 0:
        return float("nan")
    return 100.0 / value


def erp(
    earnings_yield_pct_value: Any,
    bond_yield_pct: Any,
    mode: str = "difference",
) -> float | pd.Series:
    """计算股债性价比（ERP）。

    difference: ERP = 盈利收益率 - 10Y 国债收益率（百分点）。
    ratio:      ERP = 盈利收益率 / 10Y 国债收益率（倍数）。

    Args:
        earnings_yield_pct_value: 盈利收益率（百分数）。
        bond_yield_pct: 10Y 国债收益率（百分数）。
        mode: "difference" 或 "ratio"。

    Returns:
        ERP 数值；输入无效或比值的分母为 0 时返回 nan。
    """
    if mode not in {"difference", "ratio"}:
        raise ValueError(f"不支持的 ERP 模式: {mode!r}")

    if isinstance(earnings_yield_pct_value, pd.Series) or isinstance(bond_yield_pct, pd.Series):
        ey = (
            earnings_yield_pct_value
            if isinstance(earnings_yield_pct_value, pd.Series)
            else pd.Series(earnings_yield_pct_value)
        )
        by = (
            bond_yield_pct
            if isinstance(bond_yield_pct, pd.Series)
            else pd.Series(bond_yield_pct, index=ey.index)
        )
        ey = pd.to_numeric(ey, errors="coerce")
        by = pd.to_numeric(by, errors="coerce")
        ey, by = ey.align(by, join="inner")
        if mode == "difference":
            return (ey - by).rename("erp")
        result = ey / by.where(by != 0)
        return result.rename("erp_ratio")

    ey_value = float(earnings_yield_pct_value)
    by_value = float(bond_yield_pct)
    if not np.isfinite(ey_value) or not np.isfinite(by_value):
        return float("nan")
    if mode == "difference":
        return ey_value - by_value
    if by_value == 0:
        return float("nan")
    return ey_value / by_value


def implied_earnings(close: Any, pe: Any) -> float | pd.Series:
    """由指数点位与 PE 反推隐含 TTM 盈利。

    公式：盈利 = 指数点位 / PE。可用于从价格与 PE 历史重建盈利序列，
    进而计算盈利增速（g）。

    Args:
        close: 指数收盘点位，标量或 Series。
        pe: 对应 PE，标量或 Series。

    Returns:
        隐含盈利（与点位同单位）；PE <= 0 时为 nan。
    """
    if isinstance(close, pd.Series) or isinstance(pe, pd.Series):
        c = close if isinstance(close, pd.Series) else pd.Series(close)
        p = pe if isinstance(pe, pd.Series) else pd.Series(pe, index=c.index)
        c = pd.to_numeric(c, errors="coerce")
        p = pd.to_numeric(p, errors="coerce")
        c, p = c.align(p, join="inner")
        return (c / p.where(p > 0)).rename("implied_earnings")
    c_value, p_value = float(close), float(pe)
    if not np.isfinite(c_value) or not np.isfinite(p_value) or p_value <= 0:
        return float("nan")
    return c_value / p_value
