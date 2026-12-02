"""历史分位、滚动分位带与 z-score。

功能：
    计算当前值在历史样本中的分位（0–100）、逐日滚动分位、滚动分位带，
    以及“越便宜分越高”的方向转换。

约定：
    - 分位 = 历史样本中 <= 当前值的比例 × 100。
    - 输入序列必须使用 DatetimeIndex。
    - 窗口按自然年（365.25 天）近似。

用法：
    from indexval.compute.percentile import latest_percentile, cheap_percentile
    p = latest_percentile(pe_series, window_years=10)
    cheap = cheap_percentile(p, higher_is_cheaper=False)
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd


def _clean_series(series: pd.Series) -> pd.Series:
    """清洗分位计算输入。

    Args:
        series: 原始序列，必须带 DatetimeIndex。

    Returns:
        去除缺失、去重并升序排列的数值 Series。

    Raises:
        TypeError: 索引不是 DatetimeIndex。
    """
    if not isinstance(series, pd.Series):
        raise TypeError("series 必须是 pandas.Series")
    if not isinstance(series.index, pd.DatetimeIndex):
        raise TypeError("series 必须使用 DatetimeIndex")
    result = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    result = result[~result.index.duplicated(keep="last")]
    return result.astype(float)


def _window_start(end: pd.Timestamp, window_years: float | None) -> pd.Timestamp | None:
    """计算回看窗口起点。

    Args:
        end: 窗口终点。
        window_years: 回看年数；None 表示全历史。

    Returns:
        起点时间戳或 None。
    """
    if window_years is None:
        return None
    return end - pd.Timedelta(days=365.25 * float(window_years))


def latest_percentile(
    series: pd.Series,
    value: float | None = None,
    window_years: float | None = None,
) -> float:
    """计算某个值在历史窗口中的分位。

    Args:
        series: 历史序列（DatetimeIndex）。
        value: 待比较的值；None 表示使用序列最后一个值。
        window_years: 回看年数；None 表示全历史。

    Returns:
        0–100 的分位；无有效样本时返回 nan。
    """
    s = _clean_series(series)
    if s.empty:
        return float("nan")
    if value is None:
        value = float(s.iloc[-1])
    end = s.index[-1]
    start = _window_start(end, window_years)
    sample = s if start is None else s[s.index >= start]
    if sample.empty:
        return float("nan")
    return float((sample <= value).mean() * 100.0)


def _percentile_of_last(values: np.ndarray) -> float:
    """计算 ndarray 最后一个值在数组中的分位（供 rolling.apply 调用）。

    Args:
        values: 一维数值数组。

    Returns:
        0–100 的分位；空数组返回 nan。
    """
    if values.size == 0:
        return float("nan")
    return float((values <= values[-1]).mean() * 100.0)


def percentile_series(
    series: pd.Series,
    window_years: float | None = None,
    min_periods: int = 252,
) -> pd.Series:
    """计算逐点滚动历史分位。

    Args:
        series: 历史序列（DatetimeIndex）。
        window_years: 回看年数；None 表示扩张窗口（全历史）。
        min_periods: 最小样本数，默认 252（约一年日频）。

    Returns:
        与输入等长的 0–100 分位序列。

    性能说明：
        使用 pandas rolling.apply，日频 5000 点约需数秒；建议只在报告生成时调用。
    """
    s = _clean_series(series)
    if len(s) < min_periods:
        return pd.Series(np.nan, index=s.index, name="percentile")
    if window_years is None:
        rolled = s.expanding(min_periods=min_periods).apply(_percentile_of_last, raw=True)
    else:
        window = pd.Timedelta(days=365.25 * float(window_years))
        rolled = s.rolling(window=window, min_periods=min_periods).apply(
            _percentile_of_last, raw=True
        )
    return rolled.rename("percentile")


def rolling_quantile_bands(
    series: pd.Series,
    window_years: float,
    quantiles: Sequence[float] = (0.2, 0.5, 0.8),
    min_periods: int = 252,
) -> pd.DataFrame:
    """计算滚动历史分位带（用于图表背景带）。

    Args:
        series: 历史序列（DatetimeIndex）。
        window_years: 回看年数。
        quantiles: 需要计算的分位点，默认 20/50/80 分位。
        min_periods: 最小样本数。

    Returns:
        DataFrame，列名为 p20/p50/p80 等，索引与输入一致。
    """
    s = _clean_series(series)
    window = pd.Timedelta(days=365.25 * float(window_years))
    columns: dict[str, pd.Series] = {}
    for q in quantiles:
        name = f"p{int(round(q * 100))}"
        columns[name] = s.rolling(window=window, min_periods=min_periods).quantile(q)
    if not columns:
        return pd.DataFrame(index=s.index)
    return pd.DataFrame(columns, index=s.index)


def zscore(
    series: pd.Series,
    value: float | None = None,
    window_years: float | None = None,
) -> float:
    """计算某个值的滚动 z-score。

    Args:
        series: 历史序列（DatetimeIndex）。
        value: 待计算的值；None 表示序列最后一个值。
        window_years: 回看年数；None 表示全历史。

    Returns:
        z-score；样本不足或标准差为 0 时返回 nan。
    """
    s = _clean_series(series)
    if s.empty:
        return float("nan")
    if value is None:
        value = float(s.iloc[-1])
    start = _window_start(s.index[-1], window_years)
    sample = s if start is None else s[s.index >= start]
    if len(sample) < 2:
        return float("nan")
    std = float(sample.std(ddof=0))
    if std == 0:
        return float("nan")
    return float((float(value) - float(sample.mean())) / std)


def cheap_percentile(percentile: float | pd.Series, higher_is_cheaper: bool) -> float | pd.Series:
    """把原始分位转换为“越便宜分越高”的分位。

    Args:
        percentile: 原始 0–100 分位。
        higher_is_cheaper: True 表示指标越高越便宜（如盈利收益率、ERP、股息率）；
            False 表示指标越低越便宜（如 PE、PB）。

    Returns:
        方向统一后的 0–100 分位；输入 nan 时返回 nan。
    """
    if isinstance(percentile, pd.Series):
        values = pd.to_numeric(percentile, errors="coerce")
        return (values if higher_is_cheaper else 100.0 - values).rename("cheap_percentile")
    value = float(percentile)
    if not np.isfinite(value):
        return float("nan")
    return value if higher_is_cheaper else 100.0 - value
