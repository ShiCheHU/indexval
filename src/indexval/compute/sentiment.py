"""市场温度与恐慌度（成交量口径）。

功能：
    用成交额/成交量构造两个 1–100 的市场情绪指标：
      - market_heat：近期平均成交活跃度在自身历史中的分位，越高越“热”；
      - sell_pressure：近期下跌日成交额占全部成交额的比例，越高越恐慌。

说明：
    - 成交额优先；没有成交额时退回成交量。两者都是“同一指数自身的历史分位”，
      因此不同市场的单位差异不影响结果。
    - 全部使用滚动窗口，不使用未来数据。
    - 这是“以成交方向近似买卖资金”的代理指标，不是逐笔买卖盘数据。
    - 市场温度与估值温度是两件事：前者看活跃度，后者看贵不贵。

用法：
    from indexval.compute.sentiment import market_heat, sell_pressure
    heat, heat_parts = market_heat(activity, window_days=30)
    panic, panic_parts = sell_pressure(activity, returns, window_days=30)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from indexval.compute.percentile import latest_percentile


def _clean_activity(activity: pd.Series) -> pd.Series:
    """清洗成交额/成交量序列。

    Args:
        activity: 日频成交额或成交量，需带 DatetimeIndex。

    Returns:
        去缺失、去重、升序的非负序列。
    """
    if not isinstance(activity, pd.Series):
        raise TypeError("activity 必须是 pandas.Series")
    if not isinstance(activity.index, pd.DatetimeIndex):
        raise TypeError("activity 必须使用 DatetimeIndex")
    series = pd.to_numeric(activity, errors="coerce").dropna().sort_index()
    series = series[series >= 0]
    return series[~series.index.duplicated(keep="last")].astype(float)


def market_heat(
    activity: pd.Series,
    window_days: int = 30,
    baseline_years: float = 3.0,
    min_observations: int = 120,
) -> tuple[float | None, dict[str, float]]:
    """计算市场温度（成交活跃度）。

    Args:
        activity: 日频成交额/成交量。
        window_days: 近期窗口，默认 30 个交易日。
        baseline_years: 分位回看年数，默认 3 年。
        min_observations: 最少有效交易日。

    Returns:
        (score, components)：
        - score：1–100，越高越活跃；历史不足返回 None；
        - components：近期均值、历史分位、窗口天数。
    """
    series = _clean_activity(activity)
    if len(series) < max(min_observations, window_days):
        return None, {}

    recent_mean = series.rolling(
        window_days, min_periods=max(5, window_days // 2)
    ).mean()
    percentile = latest_percentile(
        recent_mean.dropna(),
        window_years=baseline_years,
    )
    if percentile is None or not np.isfinite(percentile):
        return None, {}

    score = 1.0 + 0.99 * float(percentile)
    score = float(min(100.0, max(1.0, score)))
    latest_mean = float(recent_mean.dropna().iloc[-1]) if recent_mean.notna().any() else None
    components = {
        "activity_mean": latest_mean,
        "percentile": float(percentile),
        "window_days": float(window_days),
    }
    return score, {key: value for key, value in components.items() if value is not None}


def sell_pressure(
    activity: pd.Series,
    returns: pd.Series,
    window_days: int = 30,
) -> tuple[float | None, dict[str, float]]:
    """计算恐慌度：下跌日成交额 / 总成交额。

    Args:
        activity: 日频成交额/成交量。
        returns: 日频收益率（与 activity 对齐）。
        window_days: 近期窗口，默认 30 个交易日。

    Returns:
        (score, components)：
        - score：1–100，50 为买卖成交均衡，越高表示下跌日成交占比越高；
        - components：上涨日成交额、下跌日成交额、卖出占比、窗口天数。
    """
    act = _clean_activity(activity)
    ret = pd.to_numeric(returns, errors="coerce").dropna().sort_index()
    joined = pd.concat(
        [act.rename("activity"), ret.rename("return")],
        axis=1,
        join="inner",
    ).dropna()
    if len(joined) < max(5, min(window_days, 10)):
        return None, {}

    recent = joined.tail(window_days)
    up = float(recent.loc[recent["return"] > 0, "activity"].sum())
    down = float(recent.loc[recent["return"] < 0, "activity"].sum())
    total = up + down
    if total <= 0:
        return None, {}

    sell_share = 100.0 * down / total
    score = float(min(100.0, max(1.0, sell_share)))
    components = {
        "up_activity": up,
        "down_activity": down,
        "sell_share": sell_share,
        "window_days": float(window_days),
    }
    return score, components
