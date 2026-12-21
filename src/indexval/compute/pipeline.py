"""单指数分析流水线。

功能：
    把官方行情/PE、国债收益率、最新估值文件组装成一个指数的完整分析结果：
    盈利增速 g、格雷厄姆合理 PE 与安全边际、ERP、多窗口历史分位、综合估值温度、
    市场温度/恐慌度、风险指标，以及供报告绘图的历史序列。

说明：
    - PE-TTM 来自中证官方 index-perf 的 peg 字段；隐含盈利 = 指数点位 / PE。
    - g 由隐含盈利的滚动 CAGR 推算，默认 5 年、至少 2 年；可在 YAML 覆盖。
    - Y 使用配置的 benchmark_rate（A 股默认 cn_10y）。
    - 行业修正所需的行业数据尚未接入时，仅使用指数级 g，并在 warnings 中说明。

用法：
    from indexval.compute.pipeline import analyze_index
    analysis = analyze_index(index_cfg, daily, rates, settings, latest_official)
    analysis.latest["temperature"]
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np
import pandas as pd

from indexval.compute.graham import (
    GrahamParams,
    graham_fair_pe,
    graham_safety_margin,
)
from indexval.compute.growth import clamp_growth, trailing_cagr
from indexval.compute.percentile import (
    cheap_percentile,
    latest_percentile,
    rolling_quantile_bands,
)
from indexval.compute.risk import (
    annualized_volatility,
    calmar_ratio,
    drawdown_recovery,
    max_drawdown,
    max_drawdown_window,
    rolling_drawdown,
    rolling_volatility,
    sharpe_ratio,
    sortino_ratio,
    to_returns,
)
from indexval.compute.score import band_for_value, valuation_temperature
from indexval.compute.sentiment import market_heat, sell_pressure
from indexval.compute.valuation import earnings_yield_pct, erp, implied_earnings
from indexval.compute.industry import (
    SectorFairPeParams,
    SectorFairPeResult,
    sector_fair_pe,
)
from indexval.config import IndexConfig, Settings


@dataclass
class IndexAnalysis:
    """单个指数的分析结果。

    Attributes:
        index: 指数配置。
        history: 日频历史表，含日期、PE、盈利、g、合理 PE、安全边际、ERP、
            回撤、滚动波动与 PE/ERP 的滚动分位带。
        latest: 最新时点的指标字典。
        components: 综合温度实际使用的分项（0–100，越高越贵）。
        temperature: 综合估值温度（0–100）。
        temperature_coverage: 实际使用权重占配置权重的比例。
        conclusion: 按配置默认方法给出的结论文字。
        warnings: 数据质量/口径提示。
    """

    index: IndexConfig
    history: pd.DataFrame
    latest: dict[str, Any]
    components: dict[str, float]
    temperature: float
    temperature_coverage: float
    conclusion: str
    warnings: list[str] = field(default_factory=list)
    holdings: pd.DataFrame = field(default_factory=pd.DataFrame)


def graham_params_from_settings(settings: Settings) -> GrahamParams:
    """从全局配置构造格雷厄姆参数。

    Args:
        settings: 全局配置。

    Returns:
        GrahamParams。
    """
    graham = settings.graham
    return GrahamParams(
        base_pe=graham.base_pe,
        growth_multiplier=graham.growth_multiplier,
        bond_adjustment=graham.bond_adjustment,
        bond_yield_field=graham.bond_yield_field,
        growth_min_pct=graham.growth_min_pct,
        growth_max_pct=graham.growth_max_pct,
        min_bond_yield_pct=graham.min_bond_yield_pct,
        max_fair_pe=graham.max_fair_pe,
        graham_number_multiplier=graham.graham_number_multiplier,
    )


def _window_label(window_years: float | None) -> str:
    """把窗口年数转换为字典键后缀。

    Args:
        window_years: 窗口年数；None 表示全历史。

    Returns:
        形如 "5y"、"10y"、"all" 的字符串。
    """
    return "all" if window_years is None else f"{int(window_years)}y"


def _finite(value: Any) -> float | None:
    """把值转换为有限浮点数。

    Args:
        value: 任意值。

    Returns:
        float；缺失或非有限时返回 None。
    """
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if np.isfinite(numeric) else None


def _finalize_bond_analysis(
    index_cfg: IndexConfig,
    frame: pd.DataFrame,
    settings: Settings,
    warnings: list[str],
) -> IndexAnalysis:
    """完成债券指数分析：估值用 10Y 国债收益率历史分位。

    债券指数没有 PE/PB/盈利，因此：
    - “估值” = 10Y 国债收益率（作为 7-10 年国债的收益率代理）在自身历史中的
      分位；收益率分位越高 = 债越便宜（结论阈值与 cheap_percentile 一致）。
    - 风险指标（波动/回撤）用指数点位计算，与股票口径相同。
    - 温度/恐慌度/格雷厄姆/ERP 不适用。

    Args:
        index_cfg: 指数配置。
        frame: 已按日期索引、并合并了基准利率的日频表（含 close、bond_yield_pct）。
        settings: 全局配置。
        warnings: 数据质量提示（会过滤与债券无关的 PE 提示）。

    Returns:
        IndexAnalysis。
    """
    warnings = [w for w in warnings if "PE-TTM" not in w and "盈利" not in w]
    warnings.append("债券指数无 PE/PB 口径；估值用 10Y 国债收益率历史分位（越高越便宜）")

    yield_series = frame["bond_yield_pct"].dropna()
    percentile_values: dict[str, float | None] = {}
    for window in settings.valuation.percentile_windows_years:
        label = _window_label(window)
        percentile_values[label] = latest_percentile(yield_series, window_years=window)
    yield_pctl_preferred = _preferred_percentile(percentile_values)

    returns = to_returns(frame["close"])
    risk_days = int(252 * settings.risk.window_years)
    risk_returns = returns.tail(risk_days)
    risk_drawdown = rolling_drawdown(frame["close"], risk_days)
    latest_row = frame.iloc[-1]
    recovery = drawdown_recovery(frame["close"], lookback_days=risk_days)
    one_year_return = (
        float(frame["close"].iloc[-1] / frame["close"].iloc[-252] - 1.0) * 100.0
        if len(frame) > 252 and frame["close"].iloc[-252] > 0
        else None
    )

    bands = rolling_quantile_bands(yield_series, settings.report.default_window_years)
    history = frame.copy()
    history = history.join(bands.add_prefix("yield_band_"), how="left")
    history["drawdown"] = risk_drawdown
    history["rolling_volatility"] = rolling_volatility(returns, window=risk_days).reindex(
        history.index
    )
    history = history.reset_index()

    latest: dict[str, Any] = {
        "date": pd.Timestamp(latest_row.name),
        "close": _finite(latest_row.get("close")),
        "bond_yield_pct": _finite(latest_row.get("bond_yield_pct")),
        "yield_pctl_preferred": yield_pctl_preferred,
        "return_1y_pct": _finite(one_year_return),
        "vol_window_pct": _finite(annualized_volatility(risk_returns)),
        "max_drawdown_window_pct": _finite(
            max_drawdown_window(frame["close"], risk_days) * 100.0
        ),
        "current_drawdown_pct": _finite(risk_drawdown.iloc[-1] * 100.0),
        "drawdown_recovery": recovery,
        "risk_window_years": settings.risk.window_years,
        "market_heat": None,
        "panic_score": None,
        "pe_ttm": None,
        "pb": None,
        "dy_pct": None,
        "graham_margin_pct": None,
        "temperature": None,
    }
    for label, value in percentile_values.items():
        latest[f"yield_pctl_{label}"] = _finite(value)
    conclusion = band_for_value(
        yield_pctl_preferred,
        settings.report.cheap_percentile_conclusion_bands,
    )
    latest["conclusion"] = conclusion
    latest["conclusion_basis"] = "yield_percentile"
    return IndexAnalysis(
        index=index_cfg,
        history=history,
        latest=latest,
        components={},
        temperature=float("nan"),
        temperature_coverage=0.0,
        conclusion=conclusion,
        warnings=warnings,
    )


def _finalize_etf_analysis(
    index_cfg: IndexConfig,
    frame: pd.DataFrame,
    settings: Settings,
    warnings: list[str],
    snapshot: Mapping[str, Any] | None,
    dividends: pd.DataFrame | None = None,
) -> IndexAnalysis:
    """完成美股 ETF 分析：价格/风险来自日线，估值来自发行商快照 + 股息率历史。

    发行商页面只提供当前 PE/PB/股息率快照（没有历史 PE/PB 序列），因此：
    - PE/PB 只展示当前快照，不计算 PE/PB 历史分位、格雷厄姆合理 PE、综合温度；
    - 用「近 12 个月拆分调整后分红 ÷ 收盘价」自算 TTM 股息率历史，计算
      股息率分位（5/10 年/全历史）；有股息率历史时，“结论”按股息率分位分档
      （分位越高 = 股息率越高 = 越便宜）；
    - 风险指标与市场温度/恐慌度用 Nasdaq 日线（close/volume）计算。

    Args:
        index_cfg: 指数配置（asset_class=etf）。
        frame: 已按日期索引的日频表（close、volume）。
        settings: 全局配置。
        warnings: 数据质量提示（会过滤与 PE 历史无关的提示）。
        snapshot: 发行商估值快照（adapters.etf.fetch_etf_snapshot 的输出）。
        dividends: 拆分调整后的分红历史（date、amount），可为 None。

    Returns:
        IndexAnalysis。
    """
    warnings = [w for w in warnings if "PE-TTM" not in w and "盈利" not in w]
    snap = dict(snapshot or {})
    if not snap:
        warnings.append("未获取到 ETF 估值快照（先运行 fetch）；PE/PB/股息率为空")

    returns = to_returns(frame["close"])
    risk_days = int(252 * settings.risk.window_years)
    risk_returns = returns.tail(risk_days)
    risk_drawdown = rolling_drawdown(frame["close"], risk_days)
    latest_row = frame.iloc[-1]
    recovery = drawdown_recovery(frame["close"], lookback_days=risk_days)
    one_year_return = (
        float(frame["close"].iloc[-1] / frame["close"].iloc[-252] - 1.0) * 100.0
        if len(frame) > 252 and frame["close"].iloc[-252] > 0
        else None
    )

    min_obs = settings.sentiment.min_observations
    if "volume" in frame.columns and frame["volume"].notna().sum() >= min_obs:
        activity = frame["volume"]
        sentiment_basis = "成交量"
    else:
        activity = pd.Series(np.nan, index=frame.index)
        sentiment_basis = None
    heat_score, heat_parts = market_heat(
        activity,
        window_days=settings.sentiment.window_days,
        baseline_years=settings.sentiment.baseline_years,
        min_observations=min_obs,
    )
    panic_score, panic_parts = sell_pressure(
        activity,
        returns,
        window_days=settings.sentiment.window_days,
    )

    # 自算 TTM 股息率：近 12 个月拆分调整后分红 / 收盘价
    dividend_yield = pd.Series(
        np.nan, index=frame.index, name="dividend_yield_pct", dtype=float
    )
    if dividends is not None and not dividends.empty:
        div_frame = dividends.copy()
        date_col = "ex_date" if "ex_date" in div_frame.columns else "date"
        amount_col = "amount" if "amount" in div_frame.columns else "dividend"
        div_frame["_date"] = pd.to_datetime(
            div_frame[date_col], errors="coerce"
        ).dt.normalize()
        div_frame["_amount"] = pd.to_numeric(div_frame[amount_col], errors="coerce")
        div_frame = div_frame.dropna(subset=["_date", "_amount"])
        div_frame = div_frame[div_frame["_amount"] > 0]
        if not div_frame.empty:
            div_series = pd.Series(
                div_frame["_amount"].to_numpy(),
                index=pd.DatetimeIndex(div_frame["_date"]),
            )
            div_series = div_series[
                ~div_series.index.duplicated(keep="last")
            ].sort_index()
            full_index = div_series.index.union(frame.index)
            trailing = (
                div_series.reindex(full_index)
                .fillna(0.0)
                .rolling("365D")
                .sum()
                .reindex(frame.index)
            )
            # 分红历史不足 12 个月时不出股息率，避免把不完整年度的分红当年化
            valid = frame.index >= (div_series.index.min() + pd.Timedelta(days=365))
            trailing = trailing.where(valid)
            dividend_yield = (
                (trailing / frame["close"]).where(frame["close"] > 0) * 100.0
            ).fillna(np.nan).rename("dividend_yield_pct")
    has_dy_history = bool(dividend_yield.notna().any())

    dy_pctl: dict[str, float | None] = {}
    if has_dy_history:
        for window in settings.valuation.percentile_windows_years:
            label = _window_label(window)
            dy_pctl[label] = latest_percentile(
                dividend_yield.dropna(), window_years=window
            )
    dy_pctl_preferred = _preferred_percentile(dy_pctl) if dy_pctl else None

    history = frame.copy()
    history["drawdown"] = risk_drawdown
    history["rolling_volatility"] = rolling_volatility(
        returns, window=risk_days
    ).reindex(history.index)
    history["dividend_yield_pct"] = dividend_yield
    if has_dy_history:
        dy_bands = rolling_quantile_bands(
            dividend_yield.dropna(), settings.report.default_window_years
        )
        history = history.join(dy_bands.add_prefix("dy_band_"), how="left")
    history = history.reset_index()

    latest: dict[str, Any] = {
        "date": pd.Timestamp(latest_row.name),
        "close": _finite(latest_row.get("close")),
        "pe_ttm": _finite(snap.get("pe")),
        "pb": _finite(snap.get("pb")),
        "dy_pct": _finite(snap.get("dividend_yield_pct")),
        "sec_yield_pct": _finite(snap.get("sec_yield_pct")),
        "eps_growth_pct": _finite(snap.get("eps_growth_pct")),
        "expense_pct": _finite(snap.get("expense_pct")),
        "roe_pct": _finite(snap.get("roe_pct")),
        "snapshot_as_of": snap.get("as_of"),
        "snapshot_source": snap.get("source"),
        "dy_computed_pct": (
            _finite(dividend_yield.dropna().iloc[-1]) if has_dy_history else None
        ),
        "market_heat": _finite(heat_score),
        "market_heat_components": {
            key: _finite(value) for key, value in heat_parts.items()
        },
        "panic_score": _finite(panic_score),
        "panic_components": {
            key: _finite(value) for key, value in panic_parts.items()
        },
        "sentiment_basis": sentiment_basis,
        "risk_window_years": settings.risk.window_years,
        "vol_window_pct": _finite(annualized_volatility(risk_returns)),
        "max_drawdown_window_pct": _finite(
            max_drawdown_window(frame["close"], risk_days) * 100.0
        ),
        "current_drawdown_pct": _finite(risk_drawdown.iloc[-1] * 100.0),
        "drawdown_recovery": recovery,
        "return_1y_pct": _finite(one_year_return),
        "temperature": None,
    }
    for label, value in dy_pctl.items():
        latest[f"dy_pctl_{label}"] = _finite(value)
    if dy_pctl_preferred is not None:
        latest["dy_pctl_preferred"] = _finite(dy_pctl_preferred)

    if has_dy_history and dy_pctl_preferred is not None and np.isfinite(dy_pctl_preferred):
        conclusion = band_for_value(
            float(dy_pctl_preferred),
            settings.report.cheap_percentile_conclusion_bands,
        )
        conclusion_basis = "etf_dividend_yield_percentile"
        warnings.append(
            "ETF 无历史 PE/PB 序列：PE/PB 仅发行商当前快照，不计算 PE/PB 分位、"
            "格雷厄姆合理 PE 与综合温度；结论基于股息率历史分位（自算 TTM 股息率，越高越便宜）"
        )
    else:
        conclusion = band_for_value(None, settings.report.graham_conclusion_bands)
        conclusion_basis = "etf_snapshot"
        warnings.append(
            "ETF 仅有发行商当前估值快照，无历史 PE/PB 序列且无分红历史："
            "不计算历史分位、格雷厄姆合理 PE 与综合温度"
        )
    latest["conclusion"] = conclusion
    latest["conclusion_basis"] = conclusion_basis
    return IndexAnalysis(
        index=index_cfg,
        history=history,
        latest=latest,
        components={},
        temperature=float("nan"),
        temperature_coverage=0.0,
        conclusion=conclusion,
        warnings=warnings,
    )


def _preferred_percentile(values: Mapping[str, Any]) -> float | None:
    """从多窗口分位中优先选取 10 年，其次全历史，再次 5 年。

    Args:
        values: 形如 {"pe_pctl_5y": 42, "pe_pctl_10y": 55} 的字典。

    Returns:
        选取的分位；全部缺失时返回 None。
    """
    for label in ("10y", "all", "5y"):
        value = _finite(values.get(label))
        if value is not None:
            return value
    for value in values.values():
        numeric = _finite(value)
        if numeric is not None:
            return numeric
    return None


def conclusion_for(
    method: str,
    latest: Mapping[str, Any],
    settings: Settings,
) -> str:
    """按指定方法输出估值结论。

    Args:
        method: graham | pe_percentile | erp | composite。
        latest: 最新指标字典。
        settings: 全局配置（含分档阈值）。

    Returns:
        结论标签；数据不足时返回“数据不足”。
    """
    if method == "graham":
        # 行业等效合理 PE 覆盖：覆盖率达标时用行业安全边际分档（与
        # analyze_index 中的结论一致），报告里重复计算也不会回退到格雷厄姆口径。
        if (
            latest.get("conclusion_basis") == "sector_fair_pe"
            and _finite(latest.get("sector_margin_pct")) is not None
        ):
            return band_for_value(
                latest.get("sector_margin_pct"),
                settings.report.graham_conclusion_bands,
            )
        if settings.graham.conclusion_mode == "percentile":
            margin_pctl = _preferred_percentile(
                {
                    "10y": latest.get("graham_margin_pctl_10y"),
                    "all": latest.get("graham_margin_pctl_all"),
                    "5y": latest.get("graham_margin_pctl_5y"),
                }
            )
            return band_for_value(
                margin_pctl,
                settings.report.cheap_percentile_conclusion_bands,
            )
        return band_for_value(
            latest.get("graham_margin_pct"),
            settings.report.graham_conclusion_bands,
        )
    if method == "pe_percentile":
        pe_pctl = _preferred_percentile(
            {
                "10y": latest.get("pe_pctl_10y"),
                "all": latest.get("pe_pctl_all"),
                "5y": latest.get("pe_pctl_5y"),
            }
        )
        cheap = cheap_percentile(pe_pctl, higher_is_cheaper=False) if pe_pctl is not None else None
        return band_for_value(cheap, settings.report.cheap_percentile_conclusion_bands)
    if method == "erp":
        erp_pctl = _preferred_percentile(
            {
                "10y": latest.get("erp_pctl_10y"),
                "all": latest.get("erp_pctl_all"),
                "5y": latest.get("erp_pctl_5y"),
            }
        )
        return band_for_value(erp_pctl, settings.report.cheap_percentile_conclusion_bands)
    if method == "composite":
        return band_for_value(latest.get("temperature"), settings.score.bands)
    raise ValueError(f"不支持的结论方法: {method!r}")


def analyze_index(
    index_cfg: IndexConfig,
    daily: pd.DataFrame,
    rates: pd.DataFrame,
    settings: Settings,
    latest_official: Mapping[str, Any] | None = None,
    total_return: pd.DataFrame | None = None,
    holdings: pd.DataFrame | None = None,
    industry_metrics: pd.DataFrame | None = None,
    industry_growth: pd.DataFrame | None = None,
    etf_snapshot: Mapping[str, Any] | None = None,
    etf_dividends: pd.DataFrame | None = None,
) -> IndexAnalysis:
    """计算单个指数的完整分析结果。

    Args:
        index_cfg: 指数配置（提供 id、名称、基准利率字段等）。
        daily: 日频行情，至少包含 date、close；建议包含 pe_ttm。
        rates: 日频利率，包含 date 与 cn_10y/us_10y 等列。
        settings: 全局配置。
        latest_official: 最新官方估值字典（date/pe1/pe2/dy1/dy2），可为 None。
        total_return: 全收益指数日频数据（date、close），用于推导历史股息率；
            可为 None，此时只显示官方当前股息率、不参与分位/温度。
        holdings: 最新成分权重（stock_code、stock_name、weight、industry 等），
            用于详情页的持仓表与行业等效合理 PE；可为 None。
        industry_metrics: Damodaran 行业指标（universe/industry/cost_of_equity/
            growth_pct），用于行业等效合理 PE；可为 None。
        industry_growth: 中证一级行业指数历史盈利增速
            （industry_code/growth_pct），用于新兴市场行业增速；可为 None。
        etf_snapshot: 美股 ETF 发行商估值快照（adapters.etf.fetch_etf_snapshot），
            仅 asset_class=etf 时使用；可为 None。
        etf_dividends: 美股 ETF 拆分调整后分红历史（date、amount），
            用于自算 TTM 股息率历史；仅 asset_class=etf 时使用。

    Returns:
        IndexAnalysis。

    Raises:
        ValueError: daily 为空或缺少必要列。
    """
    if daily is None or daily.empty:
        raise ValueError(f"{index_cfg.name}: 没有可用的行情数据")
    if "date" not in daily.columns or "close" not in daily.columns:
        raise ValueError(f"{index_cfg.name}: daily 必须包含 date 和 close 列")

    warnings: list[str] = []
    official = dict(latest_official or {})
    official_dy = _finite(official.get("dy1"))
    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").astype("datetime64[ns]")
    frame = (
        frame.dropna(subset=["date"])
        .sort_values("date")
        .drop_duplicates(subset=["date"], keep="last")
    )
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame["close"] = frame["close"].where(frame["close"] > 0)
    if "pe_ttm" in frame.columns:
        frame["pe_ttm"] = pd.to_numeric(frame["pe_ttm"], errors="coerce")
        frame["pe_ttm"] = frame["pe_ttm"].where(frame["pe_ttm"] > 0)
    else:
        frame["pe_ttm"] = np.nan
        warnings.append("数据缺少 PE-TTM 列")
    for column in ("pb", "roe"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        else:
            frame[column] = np.nan
    frame["pb"] = frame["pb"].where(frame["pb"] > 0)
    for column in ("volume", "turnover"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
            frame[column] = frame[column].where(frame[column] >= 0)
        else:
            frame[column] = np.nan
    frame = frame.dropna(subset=["close"]).set_index("date").sort_index()
    frame.index.name = "date"

    # 合并基准利率（按日期向后取值，避免前视）
    rate_column = index_cfg.benchmark_rate
    if rates is None or rates.empty or rate_column not in rates.columns:
        frame["bond_yield_pct"] = np.nan
        warnings.append(f"缺少基准利率列 {rate_column}，ERP/格雷厄姆无法计算")
    else:
        rate_frame = rates[["date", rate_column]].copy()
        rate_frame["date"] = pd.to_datetime(rate_frame["date"], errors="coerce").astype("datetime64[ns]")
        rate_frame[rate_column] = pd.to_numeric(rate_frame[rate_column], errors="coerce")
        rate_frame = (
            rate_frame.dropna(subset=["date", rate_column])
            .sort_values("date")
            .drop_duplicates(subset=["date"], keep="last")
            .rename(columns={rate_column: "bond_yield_pct"})
        )
        merged = pd.merge_asof(
            frame.reset_index().sort_values("date"),
            rate_frame,
            on="date",
            direction="backward",
        )
        frame = merged.set_index("date").sort_index()
        frame.index.name = "date"

    # 债券指数：无 PE/PB/盈利，走收益率分位口径
    if index_cfg.asset_class == "bond":
        return _finalize_bond_analysis(index_cfg, frame, settings, warnings)
    if index_cfg.asset_class == "etf":
        return _finalize_etf_analysis(
            index_cfg, frame, settings, warnings, etf_snapshot, etf_dividends
        )

    # 历史股息率：全收益指数 / 价格指数的 12 个月收益差
    lookback = int(settings.valuation.dividend_yield_lookback_days)
    dividend_scale = 1.0
    frame["dividend_yield_raw_pct"] = np.nan
    frame["dividend_yield_pct"] = np.nan
    if total_return is not None and not total_return.empty and lookback > 0:
        tr_frame = total_return[["date", "close"]].copy()
        tr_frame["date"] = pd.to_datetime(
            tr_frame["date"], errors="coerce"
        ).astype("datetime64[ns]")
        tr_frame["close"] = pd.to_numeric(tr_frame["close"], errors="coerce")
        tr_frame = (
            tr_frame.dropna(subset=["date", "close"])
            .sort_values("date")
            .drop_duplicates(subset=["date"], keep="last")
            .set_index("date")
        )
        tr_series = tr_frame["close"].reindex(frame.index)
        growth_tr = tr_series / tr_series.shift(lookback)
        growth_price = frame["close"] / frame["close"].shift(lookback)
        frame["dividend_yield_raw_pct"] = (growth_tr / growth_price - 1.0) * 100.0
        # 12 个月窗口会在分红季集中滚入/滚出，导致台阶式跳变；
        # 用因果指数平滑（半衰期 20 个交易日）压低台阶，保留趋势。
        frame["dividend_yield_pct"] = (
            frame["dividend_yield_raw_pct"]
            .ewm(halflife=20, min_periods=5, adjust=False)
            .mean()
        )
        valid_dy = frame["dividend_yield_raw_pct"].dropna()
        if valid_dy.empty:
            warnings.append("全收益指数历史不足，无法计算历史股息率分位")
        else:
            latest_dy_raw = _finite(valid_dy.iloc[-1])
            if (
                settings.valuation.dividend_yield_anchor_to_official
                and latest_dy_raw is not None
                and latest_dy_raw > 0
                and official_dy is not None
                and official_dy > 0
            ):
                dividend_scale = float(official_dy / latest_dy_raw)
                if dividend_scale < 0.7 or dividend_scale > 1.4:
                    warnings.append(
                        f"自算股息率与官方值差异较大（自算 {latest_dy_raw:.2f}% vs "
                        f"官方 {official_dy:.2f}%），已按官方值比例校准；分位不受缩放影响"
                    )
    else:
        warnings.append(
            "未接入全收益指数，股息率历史分位不可用（仅显示官方当前股息率）"
        )
    frame["dividend_yield_display_pct"] = frame["dividend_yield_pct"] * dividend_scale

    # 隐含盈利与增速
    frame["implied_earnings"] = implied_earnings(frame["close"], frame["pe_ttm"])
    override = settings.graham.growth_overrides.get(index_cfg.id)
    if override is not None:
        growth = pd.Series(float(override), index=frame.index, name="growth_pct")
        warnings.append(f"g 使用配置覆盖值 {float(override):.2f}%")
    else:
        growth = trailing_cagr(
            frame["implied_earnings"],
            years=settings.graham.growth_window_years,
            min_years=settings.graham.growth_min_years,
        ).reindex(frame.index)
    frame["growth_pct"] = clamp_growth(
        growth,
        low=settings.graham.growth_min_pct,
        high=settings.graham.growth_max_pct,
    )
    # 行业等效合理 PE 用的指数级 g：永续模型适合更长窗口（默认 10 年），
    # 避免 5 年窗口把盈利周期低谷当成零增长。
    sector_window = settings.industry.damodaran_index_growth_window_years
    sector_growth = trailing_cagr(
        frame["implied_earnings"],
        years=sector_window,
        min_years=min(5.0, sector_window),
    ).reindex(frame.index)
    frame["growth_pct_sector"] = clamp_growth(
        sector_growth,
        low=settings.industry.damodaran_growth_min_pct,
        high=settings.industry.damodaran_growth_max_pct,
    )

    # 格雷厄姆合理 PE、安全边际
    params = graham_params_from_settings(settings)
    fair_pe = graham_fair_pe(
        frame["growth_pct"],
        frame["bond_yield_pct"],
        params,
    ).reindex(frame.index)
    frame["graham_fair_pe"] = fair_pe
    frame["graham_safety_margin"] = graham_safety_margin(
        fair_pe, frame["pe_ttm"]
    ).reindex(frame.index)

    # 行业等效合理 PE（Damodaran 行业股权成本，Gordon 模型按行业权重合成）
    sector_result: SectorFairPeResult | None = None
    sector_metrics_updated_at: Any = None
    if (
        industry_metrics is not None
        and not industry_metrics.empty
        and holdings is not None
        and not holdings.empty
        and "industry" in holdings.columns
    ):
        holdings_source = (
            str(holdings["source"].dropna().iloc[0])
            if "source" in holdings.columns and holdings["source"].notna().any()
            else ""
        )
        if holdings_source == "cni":
            # 国证官网只公开前十大权重（约覆盖一半），合成结果不可信
            warnings.append(
                "国证仅公开前十大权重（覆盖约一半），行业等效合理 PE 不输出"
            )
        else:
            labeled = holdings[holdings["industry"].notna()]
            if not labeled.empty:
                industry_weights = (
                    labeled.groupby("industry")["weight"].sum(min_count=1).to_dict()
                )
                universe = (
                    "us"
                    if index_cfg.market in settings.industry.damodaran_us_markets
                    else settings.industry.damodaran_default_universe
                )
                growth_latest = _finite(frame["growth_pct_sector"].iloc[-1])
                try:
                    growth_lookup: dict[str, float] = {}
                    if industry_growth is not None and not industry_growth.empty:
                        growth_lookup = {
                            str(row["industry_code"]): float(row["growth_pct"])
                            for _, row in industry_growth.iterrows()
                            if pd.notna(row.get("growth_pct"))
                        }
                    sector_result = sector_fair_pe(
                        industry_weights=industry_weights,
                        metrics=industry_metrics,
                        label_map=settings.industry.label_map,
                        universe=universe,
                        index_growth_pct=growth_latest,
                        params=SectorFairPeParams(
                            min_spread_pct=settings.industry.damodaran_min_spread_pct,
                            max_fair_pe=params.max_fair_pe,
                            growth_min_pct=settings.industry.damodaran_growth_min_pct,
                            growth_max_pct=settings.industry.damodaran_growth_max_pct,
                            fallback_to_index_growth=(
                                settings.industry.damodaran_fallback_to_index_growth
                            ),
                            emerging_uses_index_growth=(
                                settings.industry.damodaran_emerging_uses_index_growth
                            ),
                            min_coverage=settings.industry.min_sector_coverage,
                        ),
                        total_weight=float(holdings["weight"].sum(min_count=1)),
                        industry_growth=growth_lookup,
                        growth_index_map=settings.industry.growth_index_map,
                    )
                    if "updated_at" in industry_metrics.columns:
                        stamps = industry_metrics["updated_at"].dropna()
                        if not stamps.empty:
                            sector_metrics_updated_at = pd.Timestamp(stamps.max()).date()
                except (ValueError, KeyError) as exc:
                    warnings.append(f"行业等效合理 PE 无法计算: {exc}")
                for note in (sector_result.warnings if sector_result else []):
                    warnings.append(note)
            else:
                warnings.append("持仓数据缺少行业标签，行业等效合理 PE 不可用")
    elif industry_metrics is None or industry_metrics.empty:
        warnings.append(
            "未抓取 Damodaran 行业数据（运行 fetch 后可用），行业等效合理 PE 不可用"
        )

    # 盈利收益率与 ERP
    frame["earnings_yield_pct"] = earnings_yield_pct(frame["pe_ttm"]).reindex(frame.index)
    frame["erp"] = erp(
        frame["earnings_yield_pct"],
        frame["bond_yield_pct"],
        mode=settings.valuation.erp_mode,
    ).reindex(frame.index)

    # 多窗口历史分位（原始方向：分位越高表示该指标越高）
    percentile_values: dict[str, dict[str, float]] = {
        "pe": {},
        "pb": {},
        "erp": {},
        "margin": {},
        "dy": {},
    }
    for window in settings.valuation.percentile_windows_years:
        label = _window_label(window)
        percentile_values["pe"][label] = latest_percentile(
            frame["pe_ttm"].dropna(), window_years=window
        )
        percentile_values["pb"][label] = latest_percentile(
            frame["pb"].dropna(), window_years=window
        )
        percentile_values["erp"][label] = latest_percentile(
            frame["erp"].dropna(), window_years=window
        )
        percentile_values["margin"][label] = latest_percentile(
            frame["graham_safety_margin"].dropna(), window_years=window
        )
        percentile_values["dy"][label] = latest_percentile(
            frame["dividend_yield_pct"].dropna(), window_years=window
        )

    # 综合估值温度：0–100，越高越贵（热）。
    # 各分项统一为“越高越贵”：PE 分位本身就是；ERP/安全边际分位越高越便宜，需反向。
    pe_pctl_preferred = _preferred_percentile(percentile_values["pe"])
    pb_pctl_preferred = _preferred_percentile(percentile_values["pb"])
    erp_pctl_preferred = _preferred_percentile(percentile_values["erp"])
    margin_pctl_preferred = _preferred_percentile(percentile_values["margin"])
    dy_pctl_preferred = _preferred_percentile(percentile_values["dy"])
    components = {
        "pe_percentile": pe_pctl_preferred,
        "pb_percentile": (
            100.0 - pb_pctl_preferred if pb_pctl_preferred is not None else None
        ),
        "erp_percentile": (
            100.0 - erp_pctl_preferred if erp_pctl_preferred is not None else None
        ),
        "graham_margin_percentile": (
            100.0 - margin_pctl_preferred if margin_pctl_preferred is not None else None
        ),
        "dividend_yield_percentile": (
            100.0 - dy_pctl_preferred if dy_pctl_preferred is not None else None
        ),
    }
    components = {key: value for key, value in components.items() if value is not None}
    temperature_result = valuation_temperature(components, settings.score.weights)

    # 风险指标：默认使用可配置的最近 1 年或 3 年窗口。
    returns = to_returns(frame["close"])
    risk_days = int(252 * settings.risk.window_years)
    risk_returns = returns.tail(risk_days)
    latest_row = frame.iloc[-1]
    latest_bond = _finite(latest_row.get("bond_yield_pct")) or 0.0
    risk_drawdown = rolling_drawdown(frame["close"], risk_days)
    risk_values = {
        "vol_1y_pct": annualized_volatility(returns.tail(252)),
        "vol_3y_pct": annualized_volatility(returns.tail(756)),
        "vol_window_pct": annualized_volatility(risk_returns),
        "max_drawdown_pct": max_drawdown(frame["close"]) * 100.0,
        "max_drawdown_1y_pct": max_drawdown_window(frame["close"], 252) * 100.0,
        "max_drawdown_3y_pct": max_drawdown_window(frame["close"], 756) * 100.0,
        "max_drawdown_window_pct": max_drawdown_window(frame["close"], risk_days) * 100.0,
        "current_drawdown_pct": float(risk_drawdown.iloc[-1]) * 100.0,
        "sharpe": sharpe_ratio(risk_returns, risk_free_annual_pct=latest_bond),
        "sortino": sortino_ratio(risk_returns, risk_free_annual_pct=latest_bond),
        "calmar": calmar_ratio(frame["close"]),
    }
    recovery = drawdown_recovery(frame["close"], lookback_days=risk_days)
    # 市场温度/恐慌度：优先用成交额，没有成交额时退回成交量。
    min_obs = settings.sentiment.min_observations
    if frame["turnover"].notna().sum() >= min_obs:
        activity = frame["turnover"]
        sentiment_basis = "成交额"
    elif frame["volume"].notna().sum() >= min_obs:
        activity = frame["volume"]
        sentiment_basis = "成交量"
    else:
        activity = pd.Series(np.nan, index=frame.index)
        sentiment_basis = None
    heat_score, heat_parts = market_heat(
        activity,
        window_days=settings.sentiment.window_days,
        baseline_years=settings.sentiment.baseline_years,
        min_observations=min_obs,
    )
    panic_score, panic_parts = sell_pressure(
        activity,
        returns,
        window_days=settings.sentiment.window_days,
    )

    # 历史绘图用序列
    default_window = settings.report.default_window_years
    pe_bands = rolling_quantile_bands(frame["pe_ttm"].dropna(), default_window)
    erp_bands = rolling_quantile_bands(frame["erp"].dropna(), default_window)
    dy_bands = rolling_quantile_bands(
        frame["dividend_yield_display_pct"].dropna(), default_window
    )
    history = frame.copy()
    history = history.join(pe_bands.add_prefix("pe_band_"), how="left")
    history = history.join(erp_bands.add_prefix("erp_band_"), how="left")
    history = history.join(dy_bands.add_prefix("dy_band_"), how="left")
    history["drawdown"] = risk_drawdown
    history["rolling_volatility"] = rolling_volatility(returns, window=risk_days).reindex(history.index)
    history = history.reset_index()

    # 最新时点指标
    latest_pe = _finite(latest_row.get("pe_ttm"))
    official_date = official.get("date")
    if official_date is not None:
        try:
            official_date = pd.Timestamp(official_date)
        except (TypeError, ValueError):
            official_date = None
    if latest_official is None:
        warnings.append("未获取最新官方估值文件，股息率暂时为空")
    elif official_date is not None:
        gap_days = abs((pd.Timestamp(latest_row.name) - official_date).days)
        if gap_days > 14:
            warnings.append(
                f"官方估值文件日期为 {official_date.date()}，与行情日期相差 {gap_days} 天"
            )

    first_valid_pe = frame["pe_ttm"].first_valid_index()
    start_date = first_valid_pe if first_valid_pe is not None else frame.index[0]
    history_years = max((frame.index[-1] - start_date).days / 365.25, 0.0)
    if history_years < settings.report.min_history_years_warning:
        warnings.append(f"可用历史仅 {history_years:.1f} 年，历史分位参考意义有限")
    if latest_pe is None:
        warnings.append("最新 PE-TTM 缺失，分位/格雷厄姆/温度可能为空")
    if _finite(latest_row.get("growth_pct")) is None:
        warnings.append("盈利增速 g 无法计算（历史不足或盈利为负），格雷厄姆结果为空")
    if _finite(latest_row.get("bond_yield_pct")) is None:
        warnings.append("基准利率缺失，ERP/格雷厄姆为空")
    if heat_score is None:
        warnings.append("成交额/成交量历史不足，市场温度为空")
    if panic_score is None:
        warnings.append("成交额/成交量历史不足，恐慌度为空")
    if index_cfg.market in {"US", "HK"} and _finite(latest_row.get("roe")) is not None:
        warnings.append("ROE 为蛋卷 PB/PE 推导口径，可能高于官方指数口径")
    if temperature_result.score == temperature_result.score and temperature_result.coverage < 1:
        warnings.append(
            f"综合温度仅使用可用分项，权重覆盖率 {temperature_result.coverage * 100:.0f}%"
        )

    dy_valid = frame["dividend_yield_pct"].dropna()
    dy_latest_raw = _finite(dy_valid.iloc[-1]) if not dy_valid.empty else None
    dy_latest_display = (
        dy_latest_raw * dividend_scale if dy_latest_raw is not None else None
    )
    latest: dict[str, Any] = {
        "date": pd.Timestamp(latest_row.name),
        "close": _finite(latest_row.get("close")),
        "pe_ttm": latest_pe,
        "earnings_yield_pct": _finite(latest_row.get("earnings_yield_pct")),
        "pb": _finite(latest_row.get("pb")),
        "dy_pct": official_dy if official_dy is not None else dy_latest_display,
        "dy2_pct": _finite(official.get("dy2")),
        "dy_computed_pct": dy_latest_raw,
        "dy_computed_display_pct": dy_latest_display,
        "dy_scale": dividend_scale,
        "roe_pct": _finite(latest_row.get("roe")),
        "erp": _finite(latest_row.get("erp")),
        "bond_yield_pct": _finite(latest_row.get("bond_yield_pct")),
        "graham_fair_pe": _finite(latest_row.get("graham_fair_pe")),
        "graham_margin_pct": (
            _finite(latest_row.get("graham_safety_margin")) * 100.0
            if _finite(latest_row.get("graham_safety_margin")) is not None
            else None
        ),
        "growth_pct": _finite(latest_row.get("growth_pct")),
        "growth_pct_sector": _finite(latest_row.get("growth_pct_sector")),
        "temperature": _finite(temperature_result.score),
        "temperature_coverage": temperature_result.coverage,
        "market_heat": _finite(heat_score),
        "market_heat_components": {
            key: _finite(value) for key, value in heat_parts.items()
        },
        "panic_score": _finite(panic_score),
        "panic_components": {
            key: _finite(value) for key, value in panic_parts.items()
        },
        "sentiment_basis": sentiment_basis,
        "history_years": history_years,
        "official_date": official_date,
        "official_pe1": _finite(official.get("pe1")),
        "official_pe2": _finite(official.get("pe2")),
        "risk_window_years": settings.risk.window_years,
        "vol_1y_pct": _finite(risk_values["vol_1y_pct"]),
        "vol_3y_pct": _finite(risk_values["vol_3y_pct"]),
        "vol_window_pct": _finite(risk_values["vol_window_pct"]),
        "max_drawdown_pct": _finite(risk_values["max_drawdown_pct"]),
        "max_drawdown_1y_pct": _finite(risk_values["max_drawdown_1y_pct"]),
        "max_drawdown_3y_pct": _finite(risk_values["max_drawdown_3y_pct"]),
        "max_drawdown_window_pct": _finite(risk_values["max_drawdown_window_pct"]),
        "current_drawdown_pct": _finite(risk_values["current_drawdown_pct"]),
        "drawdown_recovery": recovery,
        "sharpe": _finite(risk_values["sharpe"]),
        "sortino": _finite(risk_values["sortino"]),
        "calmar": _finite(risk_values["calmar"]),
    }
    for label, value in percentile_values["pe"].items():
        latest[f"pe_pctl_{label}"] = _finite(value)
    for label, value in percentile_values["pb"].items():
        latest[f"pb_pctl_{label}"] = _finite(value)
    for label, value in percentile_values["erp"].items():
        latest[f"erp_pctl_{label}"] = _finite(value)
    for label, value in percentile_values["margin"].items():
        latest[f"graham_margin_pctl_{label}"] = _finite(value)
    for label, value in percentile_values["dy"].items():
        latest[f"dy_pctl_{label}"] = _finite(value)

    # 行业等效合理 PE 的结论覆盖
    sector_fair = sector_result.fair_pe if sector_result else None
    latest["sector_fair_pe"] = _finite(sector_fair)
    latest["sector_fair_pe_coverage"] = (
        _finite(sector_result.coverage) if sector_result else None
    )
    latest["sector_fair_pe_effective_coverage"] = (
        _finite(sector_result.effective_coverage) if sector_result else None
    )
    latest["sector_fair_pe_rows"] = sector_result.rows if sector_result else []
    latest["sector_metrics_updated_at"] = sector_metrics_updated_at
    sector_margin_pct: float | None = None
    if sector_fair is not None and latest_pe is not None and latest_pe > 0:
        sector_margin_pct = (sector_fair / latest_pe - 1.0) * 100.0
    latest["sector_margin_pct"] = _finite(sector_margin_pct)
    latest["conclusion_basis"] = "graham"
    conclusion = conclusion_for(settings.valuation.method, latest, settings)
    if (
        settings.valuation.method == "graham"
        and settings.industry.damodaran_use_for_conclusion
        and sector_margin_pct is not None
    ):
        conclusion = band_for_value(
            sector_margin_pct, settings.report.graham_conclusion_bands
        )
        latest["conclusion_basis"] = "sector_fair_pe"
        warnings.append(
            f"结论基于行业等效合理 PE（覆盖率 "
            f"{latest['sector_fair_pe_effective_coverage'] * 100:.0f}%）"
        )
    latest["conclusion"] = conclusion

    return IndexAnalysis(
        index=index_cfg,
        history=history,
        latest=latest,
        components=components,
        temperature=float(temperature_result.score),
        temperature_coverage=float(temperature_result.coverage),
        conclusion=conclusion,
        warnings=warnings,
        holdings=(holdings.copy() if holdings is not None else pd.DataFrame()),
    )
