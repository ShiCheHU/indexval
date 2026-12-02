"""综合估值温度与结论分档。

功能：
    把多个方向统一后的分项（0–100，越高越贵，即“温度越高”）按配置权重
    合成估值温度；缺失分项自动剔除并重新归一化，并输出实际使用的分项与覆盖率。
    另提供按阈值输出文字结论的函数。

约定：
    - 输入分项必须是“越高越贵”的方向。PE 分位天然如此；ERP、安全边际等
      “越高越便宜”的指标需取 100 - 分位。
    - 权重只要求非负，不要求合计为 1；函数内部会归一化。
    - 无任何可用分项时温度为 nan，结论为“数据不足”。

用法：
    from indexval.compute.score import valuation_temperature, band_for_value
    result = valuation_temperature(
        components={"pe_percentile": 72, "pb_percentile": 65},
        weights={"pe_percentile": 1, "pb_percentile": 1, "erp_percentile": 1},
    )
    label = band_for_value(result.score, bands)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

import numpy as np


@dataclass(frozen=True)
class TemperatureResult:
    """综合估值温度结果。

    Attributes:
        score: 0–100 的加权温度（越高越贵）；无可用分项时为 nan。
        used_components: 实际参与计算的 {分项: 值}。
        used_weights: 归一化后的 {分项: 权重}。
        coverage: 参与计算的权重占全部配置权重的比例（0–1）。
    """

    score: float
    used_components: Mapping[str, float] = field(default_factory=dict)
    used_weights: Mapping[str, float] = field(default_factory=dict)
    coverage: float = 0.0


def valuation_temperature(
    components: Mapping[str, float | None],
    weights: Mapping[str, float],
) -> TemperatureResult:
    """按权重合成估值温度。

    Args:
        components: 方向统一后的分项值（0–100，越高越贵）；None/nan 会被剔除。
        weights: 各分项权重（非负）。

    Returns:
        TemperatureResult：温度、实际使用分项与覆盖率。
    """
    total_configured = 0.0
    used_weight = 0.0
    weighted_sum = 0.0
    used_components: dict[str, float] = {}
    used_weights: dict[str, float] = {}

    for key, weight in weights.items():
        weight_value = float(weight)
        if weight_value < 0:
            raise ValueError(f"权重不能为负: {key}={weight}")
        total_configured += weight_value
        value = components.get(key)
        if value is None:
            continue
        try:
            value_float = float(value)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(value_float):
            continue
        used_weight += weight_value
        weighted_sum += value_float * weight_value
        used_components[key] = value_float
        used_weights[key] = weight_value

    if total_configured <= 0 or used_weight <= 0:
        return TemperatureResult(score=float("nan"), coverage=0.0)

    normalized_weights = {key: weight / used_weight for key, weight in used_weights.items()}
    score = weighted_sum / used_weight
    coverage = used_weight / total_configured
    return TemperatureResult(
        score=float(score),
        used_components=used_components,
        used_weights=normalized_weights,
        coverage=float(coverage),
    )


def band_for_value(
    value: float | None,
    bands: Sequence[tuple[float, str]],
    fallback: str = "数据不足",
) -> str:
    """根据阈值分档返回文字标签。

    Args:
        value: 待分档的数值。
        bands: 按上限升序排列的 (upper, label) 序列。
        fallback: 数值缺失时的标签。

    Returns:
        命中的标签；数值为 nan/None 时返回 fallback。
    """
    if value is None:
        return fallback
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return fallback
    if not np.isfinite(numeric):
        return fallback
    for upper, label in bands:
        if numeric <= float(upper):
            return label
    return bands[-1][1] if bands else fallback
