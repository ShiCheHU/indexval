"""风险指标计算。

功能：
    基于指数收盘价/日收益率计算年化波动、最大回撤、当前回撤、回撤修复、
    夏普、索提诺、卡玛比率与下行波动率。

约定：
    - 输入价格序列需按时间升序；年化默认使用 252 个交易日。
    - 最大回撤以正数表示（0.25 = 25%）。
    - 当前回撤以非正数表示（-0.08 = 当前较历史高点低 8%）。
    - 夏普/索提诺使用百分数形式的无风险利率输入（如 1.8 表示 1.8%）。

用法：
    from indexval.compute.risk import annualized_volatility, max_drawdown, sharpe_ratio
    vol = annualized_volatility(returns)
    mdd = max_drawdown(prices)
    sharpe = sharpe_ratio(returns, risk_free_annual_pct=1.8)
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def _clean_prices(prices: pd.Series) -> pd.Series:
    """清洗价格序列。

    Args:
        prices: 价格序列。

    Returns:
        去缺失、升序的数值 Series；若索引可排序则排序。
    """
    series = pd.to_numeric(prices, errors="coerce").dropna()
    try:
        series = series.sort_index()
    except TypeError:  # pragma: no cover - 非可排序索引
        pass
    return series.astype(float)


def to_returns(prices: pd.Series) -> pd.Series:
    """把价格序列转换为简单日收益率。

    Args:
        prices: 价格序列。

    Returns:
        收益率 Series（首个值为 nan 已去除）。
    """
    series = _clean_prices(prices)
    returns = series.pct_change().dropna()
    return returns.rename("return")


def annualized_volatility(returns: pd.Series, periods_per_year: int = 252) -> float:
    """计算年化波动率（百分数）。

    Args:
        returns: 日收益率序列（小数）。
        periods_per_year: 年化周期数，默认 252。

    Returns:
        年化波动率百分数；样本不足时返回 nan。
    """
    series = pd.to_numeric(returns, errors="coerce").dropna()
    if len(series) < 2:
        return float("nan")
    return float(series.std(ddof=1) * np.sqrt(periods_per_year) * 100.0)


def drawdown_series(prices: pd.Series) -> pd.Series:
    """计算逐日回撤序列。

    Args:
        prices: 价格序列。

    Returns:
        回撤序列（小数，<= 0），名称为 drawdown。
    """
    series = _clean_prices(prices)
    if series.empty:
        return pd.Series(dtype=float, name="drawdown")
    peak = series.cummax()
    drawdown = series / peak - 1.0
    return drawdown.rename("drawdown")


def max_drawdown(prices: pd.Series) -> float:
    """计算历史最大回撤（正数）。

    Args:
        prices: 价格序列。

    Returns:
        最大回撤，0.25 表示 25%；样本为空时返回 nan。
    """
    drawdown = drawdown_series(prices)
    if drawdown.empty:
        return float("nan")
    return float(-drawdown.min())


def current_drawdown(prices: pd.Series) -> float:
    """计算当前回撤（非正数）。

    Args:
        prices: 价格序列。

    Returns:
        最新价相对历史高点的回撤，-0.08 表示低 8%；样本为空时返回 nan。
    """
    drawdown = drawdown_series(prices)
    if drawdown.empty:
        return float("nan")
    return float(drawdown.iloc[-1])


def cagr(prices: pd.Series, periods_per_year: int = 252) -> float:
    """计算价格序列的年化复合收益率（小数）。

    Args:
        prices: 价格序列；若索引为 DatetimeIndex，优先按实际年数计算。
        periods_per_year: 无日期索引时的年化周期数。

    Returns:
        年化收益率（小数，0.08 表示 8%）；样本不足时返回 nan。
    """
    series = _clean_prices(prices)
    if len(series) < 2 or float(series.iloc[0]) <= 0:
        return float("nan")
    if isinstance(series.index, pd.DatetimeIndex):
        years = (series.index[-1] - series.index[0]).days / 365.25
    else:
        years = (len(series) - 1) / float(periods_per_year)
    if years <= 0:
        return float("nan")
    return float((series.iloc[-1] / series.iloc[0]) ** (1.0 / years) - 1.0)


def downside_deviation(
    returns: pd.Series,
    minimum_acceptable_return: float = 0.0,
    periods_per_year: int = 252,
) -> float:
    """计算年化下行波动率（小数）。

    Args:
        returns: 日收益率序列（小数）。
        minimum_acceptable_return: 最低可接受日收益，默认 0。
        periods_per_year: 年化周期数。

    Returns:
        年化下行波动率（小数）；无下行样本时返回 nan。
    """
    series = pd.to_numeric(returns, errors="coerce").dropna()
    if series.empty:
        return float("nan")
    downside = np.minimum(series.to_numpy() - minimum_acceptable_return, 0.0)
    if np.all(downside == 0):
        return float("nan")
    return float(np.sqrt(np.mean(downside**2)) * np.sqrt(periods_per_year))


def sharpe_ratio(
    returns: pd.Series,
    risk_free_annual_pct: float = 0.0,
    periods_per_year: int = 252,
) -> float:
    """计算年化夏普比率。

    Args:
        returns: 日收益率序列（小数）。
        risk_free_annual_pct: 年化无风险利率（百分数，如 1.8）。
        periods_per_year: 年化周期数。

    Returns:
        夏普比率；样本不足或波动为 0 时返回 nan。
    """
    series = pd.to_numeric(returns, errors="coerce").dropna()
    if len(series) < 2:
        return float("nan")
    rf_per_period = (risk_free_annual_pct / 100.0) / periods_per_year
    excess = series - rf_per_period
    std = float(excess.std(ddof=1))
    if std == 0:
        return float("nan")
    return float(excess.mean() / std * np.sqrt(periods_per_year))


def sortino_ratio(
    returns: pd.Series,
    risk_free_annual_pct: float = 0.0,
    periods_per_year: int = 252,
    minimum_acceptable_return: float = 0.0,
) -> float:
    """计算年化索提诺比率。

    Args:
        returns: 日收益率序列（小数）。
        risk_free_annual_pct: 年化无风险利率（百分数）。
        periods_per_year: 年化周期数。
        minimum_acceptable_return: 最低可接受日收益，默认 0。

    Returns:
        索提诺比率；无下行样本时返回 nan。
    """
    series = pd.to_numeric(returns, errors="coerce").dropna()
    if len(series) < 2:
        return float("nan")
    rf_per_period = (risk_free_annual_pct / 100.0) / periods_per_year
    excess = series - rf_per_period
    dd = downside_deviation(
        series,
        minimum_acceptable_return=minimum_acceptable_return,
        periods_per_year=periods_per_year,
    )
    if not np.isfinite(dd) or dd == 0:
        return float("nan")
    return float(excess.mean() * periods_per_year / dd)


def calmar_ratio(prices: pd.Series) -> float:
    """计算卡玛比率（年化收益 / 最大回撤）。

    Args:
        prices: 价格序列。

    Returns:
        卡玛比率；最大回撤为 0 时返回 nan。
    """
    annual_return = cagr(prices)
    mdd = max_drawdown(prices)
    if not np.isfinite(annual_return) or not np.isfinite(mdd) or mdd == 0:
        return float("nan")
    return float(annual_return / mdd)


def rolling_volatility(
    returns: pd.Series,
    window: int = 252,
    periods_per_year: int = 252,
) -> pd.Series:
    """计算滚动年化波动率。

    Args:
        returns: 日收益率序列（小数）。
        window: 滚动窗口（交易日），默认 252。
        periods_per_year: 年化周期数。

    Returns:
        年化波动率百分数序列。
    """
    series = pd.to_numeric(returns, errors="coerce")
    result = series.rolling(window=window, min_periods=max(2, window // 2)).std(ddof=1)
    return (result * np.sqrt(periods_per_year) * 100.0).rename("rolling_volatility")


def rolling_drawdown(
    prices: pd.Series,
    window_days: int = 252,
) -> pd.Series:
    """计算相对“滚动窗口最高点”的回撤。

    与全历史回撤不同，这里每个日期只和过去 window_days 个交易日的高点比较，
    避免多年前的历史高点长期压制当前回撤。

    Args:
        prices: 价格序列。
        window_days: 回看交易日数，默认 252（约 1 年）。

    Returns:
        回撤序列（小数，<= 0），名称为 drawdown。
    """
    series = _clean_prices(prices)
    if series.empty:
        return pd.Series(dtype=float, name="drawdown")
    window = max(1, int(window_days))
    min_periods = min(window, max(1, window // 4))
    high = series.rolling(window, min_periods=min_periods).max()
    return (series / high - 1.0).rename("drawdown")


def max_drawdown_window(prices: pd.Series, days: int = 252) -> float:
    """计算最近 N 个交易日内的最大回撤。

    Args:
        prices: 价格序列。
        days: 回看交易日数，默认 252（约 1 年）。

    Returns:
        最大回撤（正数）；样本不足时返回 nan。
    """
    series = _clean_prices(prices).tail(int(days))
    if len(series) < 2:
        return float("nan")
    return max_drawdown(series)


def drawdown_recovery(
    prices: pd.Series,
    lookback_days: int = 252,
) -> dict[str, Any]:
    """分析最近一段窗口内最大回撤的修复情况。

    Args:
        prices: 价格序列。
        lookback_days: 回看交易日数，默认 252。

    Returns:
        字典：
        - max_drawdown_pct：窗口内最大回撤（百分数）；
        - peak_date / trough_date：回撤起点/低点；
        - recovery_date：收复起点净值的日期；未修复为 None；
        - recovery_days：低点到修复（或至今）的交易日数；
        - status：已修复 / 修复中 / 无回撤。
    """
    series = _clean_prices(prices).tail(int(lookback_days))
    if len(series) < 2:
        return {
            "max_drawdown_pct": float("nan"),
            "peak_date": None,
            "trough_date": None,
            "recovery_date": None,
            "recovery_days": None,
            "status": "数据不足",
        }

    drawdown = series / series.cummax() - 1.0
    trough_date = drawdown.idxmin()
    trough_value = float(drawdown.min())
    if trough_value >= 0:
        return {
            "max_drawdown_pct": 0.0,
            "peak_date": series.index[-1],
            "trough_date": series.index[-1],
            "recovery_date": series.index[-1],
            "recovery_days": 0,
            "status": "无回撤",
        }

    peak_slice = series.loc[:trough_date]
    peak_value = float(peak_slice.max())
    peak_date = peak_slice.idxmax()
    after_trough = series.loc[trough_date:].iloc[1:]
    recovered = after_trough[after_trough >= peak_value]
    if not recovered.empty:
        recovery_date = recovered.index[0]
        recovery_days = int(len(after_trough.loc[:recovery_date]))
        status = "已修复"
    else:
        recovery_date = None
        recovery_days = int(len(after_trough))
        status = "修复中"

    return {
        "max_drawdown_pct": float(-trough_value * 100.0),
        "peak_date": peak_date,
        "trough_date": trough_date,
        "recovery_date": recovery_date,
        "recovery_days": recovery_days,
        "status": status,
    }
