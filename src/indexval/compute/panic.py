"""市场恐慌度（价格压力）指标。

功能：
    用纯价格序列构造一个 1–100 的“恐慌度”，数值越高表示短期价格压力越大。
    它与估值温度是两件事：
      - 估值温度回答“贵不贵”；
      - 恐慌度回答“最近跌得急不急、波动大不大、离高点远不远”。

方法：
    对以下四个压力指标，分别计算当前值在过去 3 年历史中的分位（0–100，
    越高表示压力越大），再等权平均，映射到 1–100：
      1. 20 日收益为负的幅度（动量压力）；
      2. 20 日已实现波动率（波动压力）；
      3. 当前相对历史高点的回撤（回撤压力）；
      4. 当前相对 60 日高点的距离（距高点压力）。

说明：
    - 全部使用滚动窗口，不使用未来数据。
    - 至少需要约 120 个有效交易日；历史不足时返回 None。
    - 这是价格压力指标，不包含估值、利率、VIX 或资金面；后续可把 VIX
      作为美股的可选分项，但当前为了跨市场一致，先用纯价格口径。

用法：
    from indexval.compute.panic import market_panic
    score, parts = market_panic(close_series)
    # score: 1–100 或 None；parts: 四个分项的分位
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from indexval.compute.percentile import latest_percentile

MIN_OBSERVATIONS = 120


def market_panic(
    close: pd.Series,
    window_years: float = 3.0,
    min_observations: int = MIN_OBSERVATIONS,
) -> tuple[float | None, dict[str, float]]:
    """计算当前市场恐慌度。

    Args:
        close: 日频收盘价，必须带 DatetimeIndex。
        window_years: 分位回看年数，默认 3 年。
        min_observations: 最少有效交易日，默认 120。

    Returns:
        (score, components)：
        - score：1–100，越高越恐慌；历史不足返回 None；
        - components：各分项的 0–100 压力分位，缺失的键不会出现。
    """
    if not isinstance(close, pd.Series):
        raise TypeError("close 必须是 pandas.Series")
    if not isinstance(close.index, pd.DatetimeIndex):
        raise TypeError("close 必须使用 DatetimeIndex")

    price = pd.to_numeric(close, errors="coerce").dropna().sort_index()
    price = price[price > 0]
    if len(price) < min_observations:
        return None, {}

    returns = price.pct_change()
    ret20 = price.pct_change(20)
    vol20 = returns.rolling(20, min_periods=10).std(ddof=0) * math.sqrt(252) * 100.0
    drawdown = price / price.cummax() - 1.0
    high60 = price.rolling(60, min_periods=20).max()
    below_high = 1.0 - price / high60

    # 统一为“越高越恐慌”
    stress = {
        "momentum": -ret20,
        "volatility": vol20,
        "drawdown": -drawdown,
        "distance_from_high": below_high,
    }
    components: dict[str, float] = {}
    for name, series in stress.items():
        value = latest_percentile(
            series.dropna(),
            window_years=window_years,
        )
        if value is not None and np.isfinite(value):
            components[name] = float(value)

    if not components:
        return None, {}

    raw = float(np.mean(list(components.values())))
    score = 1.0 + 0.99 * raw
    score = float(min(100.0, max(1.0, score)))
    return score, components
