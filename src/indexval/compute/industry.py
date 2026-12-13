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

from dataclasses import dataclass, field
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


@dataclass
class SectorFairPeParams:
    """行业等效合理 PE 的参数（来自 settings.industry.damodaran）。

    Attributes:
        min_spread_pct: Gordon 模型最低 r−g 差（百分点）。
        max_fair_pe: 合理 PE 上限；None 不设上限。
        growth_min_pct: 行业增速下限（百分数），负增速截断到该值。
        growth_max_pct: 行业增速上限（百分数）；Gordon 是永续模型，
            长期增速不应超过名义 GDP 增长（Damodaran 自己用无风险利率
            做终值增速），默认 5。
        fallback_to_index_growth: 行业增速缺失时回退到指数级 g。
        emerging_uses_index_growth: Damodaran 只发布美国行业的基本面
            增速；新兴市场口径统一使用指数级 g。
        min_coverage: 覆盖率阈值。
    """

    min_spread_pct: float = 2.5
    max_fair_pe: float | None = 60.0
    growth_min_pct: float = 0.0
    growth_max_pct: float = 5.0
    fallback_to_index_growth: bool = True
    emerging_uses_index_growth: bool = True
    min_coverage: float = 0.8


@dataclass
class SectorFairPeResult:
    """行业等效合理 PE 的结果。

    Attributes:
        fair_pe: 指数等效合理 PE；覆盖率不足或没有有效行业时为 None。
        coverage: 有效行业权重 / 全部行业权重（含未映射/缺数据行业）。
        effective_coverage: 有效行业权重 / 指数总权重（含无行业标签的成分）；
            total_weight 未提供时与 coverage 相同。
        rows: 各行业明细（按权重降序）。
        warnings: 口径说明。
    """

    fair_pe: float | None
    coverage: float | None
    effective_coverage: float | None
    rows: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _gordon_pe(
    cost_of_equity_pct: float,
    growth_pct: float,
    min_spread_pct: float,
    max_fair_pe: float | None,
) -> float:
    """Gordon 模型合理 PE = (1+g)/(r-g)，g 被限制在 r-min_spread 以下。

    Args:
        cost_of_equity_pct: 股权成本 r（百分数）。
        growth_pct: 增速 g（百分数）。
        min_spread_pct: 最低 r-g 差（百分点）。
        max_fair_pe: 合理 PE 上限；None 不设上限。

    Returns:
        合理 PE；输入无效时返回 nan。
    """
    r = float(cost_of_equity_pct) / 100.0
    if not np.isfinite(r) or r <= 0:
        return float("nan")
    g = float(growth_pct) / 100.0 if np.isfinite(float(growth_pct)) else 0.0
    g = min(g, r - float(min_spread_pct) / 100.0)
    if r - g <= 0:
        return float("nan")
    value = (1.0 + g) / (r - g)
    if max_fair_pe is not None:
        value = min(value, float(max_fair_pe))
    return float(value)


def _sector_growth(
    damodaran_names: list[str],
    industry_growth: Mapping[str, float] | None,
    growth_index_map: Mapping[str, str] | None,
    index_growth_pct: float | None,
) -> float:
    """求一个行业映射组的增速。

    优先用中证一级行业指数的历史盈利增速（按 Damodaran 行业名经
    growth_index_map 映射），缺失时回退到指数级 g。

    Args:
        damodaran_names: 该标签映射到的 Damodaran 行业名列表。
        industry_growth: 中证行业指数代码 -> 增速（%）。
        growth_index_map: Damodaran 行业名 -> 中证行业指数代码。
        index_growth_pct: 指数级 g（%）。

    Returns:
        增速（%）；全部缺失时返回 0。
    """
    if industry_growth and growth_index_map:
        values: list[float] = []
        for name in damodaran_names:
            code = growth_index_map.get(name)
            if code is None:
                continue
            value = industry_growth.get(code)
            if value is not None and np.isfinite(value):
                values.append(float(value))
        if values:
            return float(np.mean(values))
    if index_growth_pct is not None and np.isfinite(index_growth_pct):
        return float(index_growth_pct)
    return 0.0


def sector_fair_pe(
    industry_weights: Mapping[str, float],
    metrics: pd.DataFrame,
    label_map: Mapping[str, str | list[str]],
    universe: str,
    index_growth_pct: float | None = None,
    params: SectorFairPeParams | None = None,
    total_weight: float | None = None,
    industry_growth: Mapping[str, float] | None = None,
    growth_index_map: Mapping[str, str] | None = None,
) -> SectorFairPeResult:
    """按行业权重合成指数“等效合理 PE”。

    各行业合理 PE 用 Gordon 模型：(1+g)/(r-g)，r 为 Damodaran 行业股权成本，
    g 为 Damodaran 行业基本面增速（缺失时回退到指数级 g 或 0）。
    指数等效合理 PE = 行业合理 PE 的权重加权平均（当前用市值权重近似）。

    Args:
        industry_weights: 行业标签 -> 权重（原始单位，内部会归一化）。
        metrics: Damodaran 行业指标表，需含 universe/industry/cost_of_equity/
            growth_pct 列（见 store.db.load_industry_metrics）。
        label_map: 本项目行业标签 -> Damodaran 行业名（或名称列表）。
        universe: us | emerging。
        index_growth_pct: 指数级 g（百分数），作为行业增速缺失时的回退。
        params: 参数；None 用默认。
        total_weight: 指数全部成分权重合计（用于 effective_coverage）；
            None 时用有行业标签的权重合计。

    Returns:
        SectorFairPeResult。

    Raises:
        ValueError: industry_weights 为空或权重合计 <= 0。
    """
    params = params or SectorFairPeParams()
    weights = pd.to_numeric(
        pd.Series(industry_weights, dtype=float), errors="coerce"
    ).clip(lower=0)
    weights = weights[weights.index.astype(str).str.strip() != ""]
    weights.index = weights.index.astype(str).str.strip()
    weights = weights[weights > 0]
    if weights.empty:
        raise ValueError("行业权重为空")
    labeled_total = float(weights.sum())
    denominator = float(total_weight) if total_weight and total_weight > 0 else labeled_total

    lookup = metrics.copy()
    lookup["industry"] = lookup["industry"].astype(str).str.strip()
    lookup = lookup[lookup["universe"].astype(str) == universe]
    warnings: list[str] = []
    rows: list[dict[str, Any]] = []
    valid_weight = 0.0
    for label in weights.sort_values(ascending=False).index:
        weight = float(weights[label])
        target = label_map.get(label)
        if target is None:
            rows.append(
                {
                    "label": label,
                    "weight_pct": weight / labeled_total * 100.0,
                    "status": "未映射",
                    "fair_pe": None,
                }
            )
            continue
        names = [target] if isinstance(target, str) else list(target)
        sub = lookup[lookup["industry"].isin(names)]
        if sub.empty:
            rows.append(
                {
                    "label": label,
                    "weight_pct": weight / labeled_total * 100.0,
                    "status": "缺行业数据",
                    "damodaran": names,
                    "fair_pe": None,
                }
            )
            continue
        cost_of_equity = float(sub["cost_of_equity"].mean())
        if universe != "us" and params.emerging_uses_index_growth:
            # Damodaran 没有新兴市场行业增速；用中证一级行业指数的历史
            # 盈利增速（按 Damodaran 行业映射），缺失时回退到指数级 g。
            growth = _sector_growth(
                names, industry_growth, growth_index_map, index_growth_pct
            )
        elif "growth_pct" in sub.columns and sub["growth_pct"].notna().any():
            growth = float(sub["growth_pct"].mean())
        elif params.fallback_to_index_growth and index_growth_pct is not None:
            growth = float(index_growth_pct)
        else:
            growth = 0.0
        growth = float(
            np.clip(growth, params.growth_min_pct, params.growth_max_pct)
        )
        fair_pe = _gordon_pe(
            cost_of_equity, growth, params.min_spread_pct, params.max_fair_pe
        )
        if not np.isfinite(fair_pe):
            rows.append(
                {
                    "label": label,
                    "weight_pct": weight / labeled_total * 100.0,
                    "status": "计算无效",
                    "damodaran": names,
                    "cost_of_equity_pct": cost_of_equity,
                    "growth_pct": growth,
                    "fair_pe": None,
                }
            )
            continue
        valid_weight += weight
        rows.append(
            {
                "label": label,
                "weight_pct": weight / labeled_total * 100.0,
                "status": "ok",
                "damodaran": names,
                "cost_of_equity_pct": cost_of_equity,
                "growth_pct": growth,
                "fair_pe": fair_pe,
            }
        )

    if not rows:
        return SectorFairPeResult(None, None, None, rows, ["没有行业数据"])

    coverage = valid_weight / labeled_total if labeled_total > 0 else 0.0
    effective_coverage = valid_weight / denominator if denominator > 0 else 0.0
    fair_pe: float | None = None
    if valid_weight > 0:
        fair_pe = float(
            sum(
                row["fair_pe"] * row["weight_pct"]
                for row in rows
                if row["fair_pe"] is not None
            )
            / sum(
                row["weight_pct"]
                for row in rows
                if row["fair_pe"] is not None
            )
        )
    if effective_coverage < params.min_coverage:
        fair_pe = None
        warnings.append(
            f"行业覆盖率 {effective_coverage * 100:.0f}% 低于阈值 "
            f"{params.min_coverage * 100:.0f}%，不输出等效合理 PE"
        )
    if rows and any(row["status"] != "ok" for row in rows):
        skipped = [row["label"] for row in rows if row["status"] != "ok"]
        warnings.append(f"部分行业未参与计算: {', '.join(skipped)}")
    return SectorFairPeResult(
        fair_pe=fair_pe,
        coverage=coverage,
        effective_coverage=effective_coverage,
        rows=rows,
        warnings=warnings,
    )
