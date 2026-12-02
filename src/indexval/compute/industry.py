"""行业修正计算。

功能：
    实现 Plan v2 约定的三种行业修正方式：
    1. 行业相对分位（行业中性温度）
    2. 行业构成不变的历史分位（合成历史盈利收益率）
    3. 行业增速进入格雷厄姆合理 PE

约定：
    - 行业权重默认来自指数成分的市值/自由流通市值权重。
    - 行业估值序列（PE/PB/盈利收益率）按日期 × 行业组织。
    - 覆盖率不足（权重合计低于 min_coverage）时返回 nan，不静默外推。

用法：
    from indexval.compute.industry import (
        sector_neutral_percentile,
        composition_adjusted_earnings_yield,
        sector_graham_fair_pe,
    )
    neutral = sector_neutral_percentile(sector_percentiles, sector_weights)
    adjusted_ep = composition_adjusted_earnings_yield(sector_ep_history, current_weights)
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from indexval.compute.graham import GrahamParams, graham_fair_pe, sector_weighted_fair_pe


def normalize_weights(weights: Any) -> pd.Series:
    """把权重归一化为和为 1。

    Args:
        weights: 映射或 Series，键为行业，值为权重。

    Returns:
        归一化后的 Series（负数截断为 0）。

    Raises:
        ValueError: 权重合计 <= 0。
    """
    series = pd.Series(weights, dtype=float) if not isinstance(weights, pd.Series) else weights.astype(float)
    series = series.clip(lower=0)
    total = float(series.sum())
    if total <= 0:
        raise ValueError("权重合计必须为正")
    return series / total


def weighted_average(
    values: pd.Series,
    weights: pd.Series,
    min_coverage: float = 0.8,
) -> float:
    """计算加权平均，允许部分缺失但要求覆盖率达标。

    Args:
        values: 待平均的值（索引为行业）。
        weights: 行业权重（索引为行业）。
        min_coverage: 有效权重占总权重的最低比例。

    Returns:
        加权平均；覆盖率不足或无有效值时返回 nan。
    """
    values = pd.to_numeric(values, errors="coerce")
    weights = pd.to_numeric(weights, errors="coerce")
    total_weight = float(weights.sum()) if weights.notna().any() else 0.0
    if total_weight <= 0:
        return float("nan")
    aligned_weights = weights.reindex(values.index)
    valid = values.notna() & aligned_weights.notna()
    available_weight = float(aligned_weights[valid].sum())
    coverage = available_weight / total_weight
    if coverage < float(min_coverage) or available_weight <= 0:
        return float("nan")
    return float((values[valid] * aligned_weights[valid]).sum() / available_weight)


def sector_neutral_percentile(
    sector_percentiles: pd.Series,
    sector_weights: pd.Series,
    min_coverage: float = 0.8,
) -> float:
    """计算指数“行业中性温度”。

    对每个行业取其在自身历史中的估值分位 p_s（0–100，越高越便宜），
    按指数行业权重加权，得到不受行业构成影响的估值温度。

    Args:
        sector_percentiles: 各行业方向统一后的分位（越高越便宜）。
        sector_weights: 指数中各行业的权重。
        min_coverage: 最低权重覆盖率。

    Returns:
        0–100 的行业中性分位；覆盖率不足时返回 nan。
    """
    return weighted_average(sector_percentiles, sector_weights, min_coverage=min_coverage)


def composition_adjusted_earnings_yield(
    sector_ep_history: pd.DataFrame,
    current_weights: pd.Series,
    min_coverage: float = 0.8,
) -> pd.Series:
    """用当前行业权重合成历史盈利收益率序列。

    公式： (E/P)_t = Σ_s w_s × (E/P)_{s,t}。
    对某日缺失的行业，用当日有效行业权重重新归一化；覆盖率低于阈值则记 nan。

    Args:
        sector_ep_history: 日期 × 行业的盈利收益率（百分数）。
        current_weights: 当前行业权重。
        min_coverage: 每日有效权重占总权重的最低比例。

    Returns:
        与 sector_ep_history 行索引一致的合成盈利收益率（百分数）。
    """
    if not isinstance(sector_ep_history.index, pd.DatetimeIndex):
        raise TypeError("sector_ep_history 必须使用 DatetimeIndex")
    weights = pd.to_numeric(
        current_weights if isinstance(current_weights, pd.Series) else pd.Series(current_weights),
        errors="coerce",
    ).clip(lower=0)
    total_weight = float(weights.sum())
    if total_weight <= 0:
        raise ValueError("current_weights 合计必须为正")
    sectors = list(weights.index)
    frame = sector_ep_history.reindex(columns=sectors).apply(pd.to_numeric, errors="coerce")
    availability = frame.notna().mul(weights, axis=1).sum(axis=1)
    coverage = availability / total_weight
    weighted_sum = frame.fillna(0.0).mul(weights, axis=1).sum(axis=1)
    result = weighted_sum / availability.where(availability > 0)
    result = result.where(coverage >= float(min_coverage))
    return result.rename("composition_adjusted_earnings_yield")


def industry_earnings_weights(profits_by_sector: Any) -> pd.Series:
    """把行业盈利转换为盈利权重（用于合成指数合理 PE）。

    Args:
        profits_by_sector: 各行业盈利（可含负值）。

    Returns:
        归一化后的盈利权重；总盈利 <= 0 时返回全 nan。
    """
    profits = pd.to_numeric(
        profits_by_sector
        if isinstance(profits_by_sector, pd.Series)
        else pd.Series(profits_by_sector),
        errors="coerce",
    )
    positive = profits.clip(lower=0)
    total = float(positive.sum())
    if total <= 0:
        return pd.Series(np.nan, index=profits.index, name="earnings_weight")
    return (positive / total).rename("earnings_weight")


def sector_graham_fair_pe(
    earnings_weights: pd.Series,
    growth_by_sector: pd.Series,
    bond_yield_pct: float,
    params: GrahamParams | None = None,
) -> float:
    """按行业增速计算各行业合理 PE，再加权合成指数合理 PE。

    Args:
        earnings_weights: 各行业盈利权重（可用 industry_earnings_weights 生成）。
        growth_by_sector: 各行业盈利增速 g_s（百分数）。
        bond_yield_pct: 无风险利率（百分数）。
        params: 格雷厄姆参数。

    Returns:
        指数合理 PE；无有效行业时返回 nan。
    """
    params = params or GrahamParams()
    weights = pd.to_numeric(
        earnings_weights if isinstance(earnings_weights, pd.Series) else pd.Series(earnings_weights),
        errors="coerce",
    )
    growth = pd.to_numeric(
        growth_by_sector if isinstance(growth_by_sector, pd.Series) else pd.Series(growth_by_sector),
        errors="coerce",
    )
    weights, growth = weights.align(growth, join="inner")
    valid = weights.notna() & growth.notna() & (weights > 0)
    if not valid.any():
        return float("nan")
    fair_pes = pd.Series(
        [graham_fair_pe(float(g), float(bond_yield_pct), params) for g in growth[valid]],
        index=growth[valid].index,
    )
    return sector_weighted_fair_pe(weights[valid], fair_pes)
