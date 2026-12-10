"""格雷厄姆估值方法。

功能：
    实现格雷厄姆 1974 修订公式、安全边际、格雷厄姆数字及其“安全边际广度”，
    以及按行业盈利权重合成指数合理 PE。

公式：
    合理 PE = (8.5 + 2g) × 4.4 / Y
    安全边际 = 合理 PE / 当前 PE - 1
    格雷厄姆数字 = sqrt(22.5 × EPS × BVPS)

约定：
    - g 与 Y 都使用百分数（例如 g=8 表示 8%，Y=1.8 表示 1.8%）。
    - 原公式的 Y 为 AAA 企业债收益率；本项目默认配置为 10Y 国债，
      属于有意偏离，报告中会注明。
    - g 默认由历史盈利 CAGR 推算并截断到配置区间，不是一致预期。

用法：
    from indexval.compute.graham import GrahamParams, graham_fair_pe, graham_safety_margin
    params = GrahamParams()
    fair = graham_fair_pe(growth_pct=8, bond_yield_pct=1.8, params=params)
    margin = graham_safety_margin(fair, current_pe=12)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class GrahamParams:
    """格雷厄姆公式参数。

    Attributes:
        base_pe: 无增长时的基础 PE，原公式为 8.5。
        growth_multiplier: 增长率乘数，原公式为 2。
        bond_adjustment: 利率调整常数，原公式为 4.4。
        bond_yield_field: 使用的无风险利率字段名（仅用于说明/报告）。
        growth_min_pct: g 下限（%）。
        growth_max_pct: g 上限（%）。
        min_bond_yield_pct: Y 的下限（%），用于避免零利率附近公式爆炸；0 表示不设下限。
        max_fair_pe: 合理 PE 上限；None 表示不设上限。
        graham_number_multiplier: 格雷厄姆数字乘数，原公式为 22.5。
    """

    base_pe: float = 8.5
    growth_multiplier: float = 2.0
    bond_adjustment: float = 4.4
    bond_yield_field: str = "cn_10y"
    growth_min_pct: float = 0.0
    growth_max_pct: float = 15.0
    min_bond_yield_pct: float = 0.0
    max_fair_pe: float | None = None
    graham_number_multiplier: float = 22.5


def _align_pair(a: Any, b: Any) -> tuple[float | pd.Series, float | pd.Series]:
    """把两个输入对齐为标量或等索引 Series。

    Args:
        a: 第一个输入。
        b: 第二个输入。

    Returns:
        (a, b)：若任一为 Series，则二者均为按内连接对齐的 Series；否则为标量。
    """
    a_series = isinstance(a, pd.Series)
    b_series = isinstance(b, pd.Series)
    if a_series and b_series:
        sa, sb = a.align(b, join="inner")
        return pd.to_numeric(sa, errors="coerce"), pd.to_numeric(sb, errors="coerce")
    if a_series:
        return pd.to_numeric(a, errors="coerce"), pd.Series(float(b), index=a.index)
    if b_series:
        return pd.Series(float(a), index=b.index), pd.to_numeric(b, errors="coerce")
    return float(a), float(b)


def graham_fair_pe(
    growth_pct: float | pd.Series,
    bond_yield_pct: float | pd.Series,
    params: GrahamParams | None = None,
) -> float | pd.Series:
    """计算格雷厄姆合理 PE。

    公式：(base_pe + growth_multiplier × g) × bond_adjustment / Y。
    g 会先被截断到 params.growth_min_pct ~ growth_max_pct。

    Args:
        growth_pct: 盈利增速（百分数），标量或 Series。
        bond_yield_pct: 无风险利率（百分数），标量或 Series。
        params: 公式参数；None 使用默认值。

    Returns:
        合理 PE（标量或 Series）；Y <= 0 或输入无效时为 nan。
    """
    params = params or GrahamParams()
    g, y = _align_pair(growth_pct, bond_yield_pct)
    if isinstance(g, pd.Series):
        g = g.clip(lower=params.growth_min_pct, upper=params.growth_max_pct)
        efficient_y = y.where(y > 0)
        if params.min_bond_yield_pct > 0:
            efficient_y = efficient_y.clip(lower=params.min_bond_yield_pct)
        result = (
            (params.base_pe + params.growth_multiplier * g)
            * params.bond_adjustment
            / efficient_y
        )
        if params.max_fair_pe is not None:
            result = result.clip(upper=params.max_fair_pe)
        return result.where(efficient_y.notna()).rename("graham_fair_pe")
    if not np.isfinite(g) or not np.isfinite(y) or y <= 0:
        return float("nan")
    g = float(np.clip(g, params.growth_min_pct, params.growth_max_pct))
    y = max(float(y), float(params.min_bond_yield_pct))
    value = (params.base_pe + params.growth_multiplier * g) * params.bond_adjustment / y
    if params.max_fair_pe is not None:
        value = min(value, float(params.max_fair_pe))
    return float(value)


def graham_safety_margin(
    fair_pe: float | pd.Series,
    current_pe: float | pd.Series,
) -> float | pd.Series:
    """计算格雷厄姆安全边际。

    公式：安全边际 = 合理 PE / 当前 PE - 1。
    结果为正表示当前估值低于合理值，为负表示高于合理值。

    Args:
        fair_pe: 合理 PE，标量或 Series。
        current_pe: 当前 PE，标量或 Series。

    Returns:
        安全边际（小数，0.2 表示 20%）；当前 PE <= 0 时为 nan。
    """
    fair, current = _align_pair(fair_pe, current_pe)
    if isinstance(fair, pd.Series):
        denominator = current.where(current > 0)
        result = fair / denominator - 1.0
        return result.where(denominator.notna()).rename("graham_safety_margin")
    if not np.isfinite(fair) or not np.isfinite(current) or current <= 0:
        return float("nan")
    return float(fair / current - 1.0)


def graham_number(
    eps: float | pd.Series,
    book_value_per_share: float | pd.Series,
    multiplier: float = 22.5,
) -> float | pd.Series:
    """计算格雷厄姆数字（每股内在价值近似）。

    公式：sqrt(multiplier × EPS × BVPS)，原公式 multiplier=22.5。

    Args:
        eps: 每股收益（TTM）。
        book_value_per_share: 每股净资产。
        multiplier: 格雷厄姆乘数，默认 22.5。

    Returns:
        格雷厄姆数字；EPS 或 BVPS <= 0 时为 nan。
    """
    e, b = _align_pair(eps, book_value_per_share)
    if isinstance(e, pd.Series):
        product = e * b
        result = np.sqrt(product.where(product > 0) * multiplier)
        return pd.Series(result, index=e.index, name="graham_number")
    if not np.isfinite(e) or not np.isfinite(b) or e <= 0 or b <= 0:
        return float("nan")
    return float(np.sqrt(multiplier * e * b))


def graham_number_breadth(
    prices: Any,
    graham_values: Any,
    market_caps: Any,
) -> float:
    """计算指数中“价格低于格雷厄姆数字”的市值占比（安全边际广度）。

    Args:
        prices: 各成分当前价格。
        graham_values: 各成分格雷厄姆数字。
        market_caps: 各成分市值，用于加权。

    Returns:
        0–100 的市值加权占比；无有效样本时返回 nan。
    """
    price = prices if isinstance(prices, pd.Series) else pd.Series(prices, dtype=float)
    graham_series = (
        graham_values if isinstance(graham_values, pd.Series) else pd.Series(graham_values, dtype=float)
    )
    caps = market_caps if isinstance(market_caps, pd.Series) else pd.Series(market_caps, dtype=float)
    price = pd.to_numeric(price, errors="coerce")
    graham_series = pd.to_numeric(graham_series, errors="coerce")
    caps = pd.to_numeric(caps, errors="coerce")
    price, graham_series = price.align(graham_series, join="inner")
    caps = caps.reindex(price.index)
    valid = price.notna() & graham_series.notna() & caps.notna() & (caps > 0)
    if not valid.any():
        return float("nan")
    total = float(caps[valid].sum())
    if total <= 0:
        return float("nan")
    below = price[valid] <= graham_series[valid]
    return float(caps[valid][below].sum() / total * 100.0)


def sector_weighted_fair_pe(
    earnings_weights: pd.Series,
    fair_pes: pd.Series,
) -> float:
    """按行业盈利权重合成指数合理 PE。

    推导：指数 PE = Σ市值 / Σ盈利。若各行业按自身合理 PE 定价，
    合理市值 = Σ 行业盈利 × 行业合理 PE，因此指数合理 PE 是各行业合理 PE
    的**盈利权重**加权平均，而不是市值权重。

    Args:
        earnings_weights: 各行业盈利占指数总盈利的比例（可未归一化）。
        fair_pes: 各行业合理 PE。

    Returns:
        指数合理 PE；无有效正权重时返回 nan。
    """
    weights = pd.to_numeric(
        earnings_weights if isinstance(earnings_weights, pd.Series) else pd.Series(earnings_weights),
        errors="coerce",
    )
    fair = pd.to_numeric(
        fair_pes if isinstance(fair_pes, pd.Series) else pd.Series(fair_pes),
        errors="coerce",
    )
    weights, fair = weights.align(fair, join="inner")
    valid = weights.notna() & fair.notna() & (weights > 0)
    if not valid.any():
        return float("nan")
    weights = weights[valid]
    fair = fair[valid]
    total = float(weights.sum())
    if total <= 0:
        return float("nan")
    return float((fair * weights).sum() / total)
