"""盈利增速计算。

功能：
    对任意时间序列计算每个时点的滚动年化复合增速（CAGR），用于格雷厄姆公式
    中的 g。默认为 5 年窗口，历史不足时退化为可用区间（不少于 2 年）。

约定：
    - 输入必须为 DatetimeIndex 的数值序列（通常是由 点位 / PE 反推的隐含盈利）。
    - 只有当前值与历史值都为正时才计算 CAGR；负盈利期返回 nan。
    - 返回百分数（例如 8.0 表示 8%）。

用法：
    from indexval.compute.growth import trailing_cagr, clamp_growth
    g = trailing_cagr(earnings, years=5, min_years=2)
    g = clamp_growth(g, low=0, high=15)
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _clean_series(series: pd.Series) -> pd.Series:
    """清洗增速输入序列。

    Args:
        series: 数值序列，需带 DatetimeIndex。

    Returns:
        去缺失、去重、升序的 Series。

    Raises:
        TypeError: 索引不是 DatetimeIndex。
    """
    if not isinstance(series, pd.Series):
        raise TypeError("series 必须是 pandas.Series")
    if not isinstance(series.index, pd.DatetimeIndex):
        raise TypeError("series 必须使用 DatetimeIndex")
    result = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    return result[~result.index.duplicated(keep="last")].astype(float)


def trailing_cagr(
    values: pd.Series,
    years: float = 5.0,
    min_years: float = 2.0,
) -> pd.Series:
    """计算逐点滚动年化增速（CAGR，百分数）。

    对每个时点 t，在 t - years 附近取不晚于该时点的最近值，计算
    (V_t / V_past)^(1 / 实际年数) - 1。若实际年数 < min_years 或任一值 <= 0，
    结果为 nan。

    Args:
        values: 数值序列（DatetimeIndex），通常为隐含盈利。
        years: 回看年数，默认 5 年。
        min_years: 允许的最小实际回看年数，默认 2 年。

    Returns:
        与输入等长的百分数 Series，名称为 growth_pct。
    """
    s = _clean_series(values)
    if s.empty:
        return pd.Series(dtype=float, name="growth_pct")
    frame = pd.DataFrame({"date": s.index, "current": s.to_numpy()})
    frame["target"] = frame["date"] - pd.Timedelta(days=365.25 * float(years))

    past = frame[["date", "current"]].rename(
        columns={"date": "past_date", "current": "past_value"}
    )
    merged = pd.merge_asof(
        frame.sort_values("target"),
        past.sort_values("past_date"),
        left_on="target",
        right_on="past_date",
        direction="backward",
    )
    # 历史不足完整窗口时，退化为“从序列最早值算到当前”的实际年数；
    # 是否可用由下面的 min_years 判断。
    if not past.empty:
        earliest_date = past.sort_values("past_date")["past_date"].iloc[0]
        earliest_value = past.sort_values("past_date")["past_value"].iloc[0]
        missing = merged["past_date"].isna()
        merged.loc[missing, "past_date"] = earliest_date
        merged.loc[missing, "past_value"] = earliest_value
    merged = merged.sort_values("date")
    elapsed = (merged["date"] - merged["past_date"]).dt.days.astype(float) / 365.25
    ratio = merged["current"] / merged["past_value"].where(merged["past_value"] > 0)
    valid = (
        elapsed.notna()
        & (elapsed >= float(min_years))
        & (merged["current"] > 0)
        & (merged["past_value"] > 0)
        & ratio.notna()
        & (ratio > 0)
    )
    with np.errstate(invalid="ignore", divide="ignore"):
        annualized = np.where(valid, np.power(ratio, 1.0 / elapsed) - 1.0, np.nan)
    result = pd.Series(
        annualized * 100.0,
        index=pd.DatetimeIndex(merged["date"]),
        name="growth_pct",
    ).sort_index()
    return result


def clamp_growth(
    values: Any,
    low: float = 0.0,
    high: float = 15.0,
) -> Any:
    """把增速截断到给定区间。

    Args:
        values: 标量或 Series/array（百分数）。
        low: 下限。
        high: 上限。

    Returns:
        与输入类型相近的截断结果；nan 保持不变。
    """
    if isinstance(values, pd.Series):
        numeric = pd.to_numeric(values, errors="coerce").astype(float)
        return numeric.clip(lower=low, upper=high).rename(values.name)
    return np.clip(values, low, high)
