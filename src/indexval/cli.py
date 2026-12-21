"""命令行入口。

功能：
    fetch   抓取指数行情/PE、PB/ROE、最新估值、成分权重与中美国债收益率，
            写入本地。中证指数走中证官网；创业板/美股/港股走国证、Nasdaq、
            HSI 行情 + 蛋卷估值。
    report  读取本地数据，计算指标并生成静态 HTML 报告。
    update  fetch + report（供 cron/launchd 定时调用）。
    info    打印当前配置与本地数据状态。

用法：
    python -m indexval.cli fetch
    python -m indexval.cli fetch --indices csi300,csi500 --no-weights
    python -m indexval.cli report --method graham
    python -m indexval.cli report --method composite --output-dir reports/composite
    python -m indexval.cli update
    python -m indexval.cli info

参数文件：
    默认读取项目根目录下 config/settings.yaml 与 config/indices.yaml；
    可用 --settings 与 --indices-file 指定其他文件。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

from indexval.adapters.base import DataSourceError, HttpClient
from indexval.adapters.cni import (
    fetch_cni_full_constituents,
    fetch_cni_index_history,
)
from indexval.adapters.csindex import (
    fetch_index_perf,
    fetch_indicator,
    fetch_weights,
)
from indexval.adapters.damodaran import (
    fetch_damodaran_metrics,
    fetch_nasdaq_stock_sector,
)
from indexval.adapters.danjuan import fetch_danjuan_valuation
from indexval.adapters.eastmoney import (
    fetch_eastmoney_history,
    fetch_stock_industries,
)
from indexval.adapters.etf import fetch_etf_dividends, fetch_etf_snapshot
from indexval.adapters.factset import (
    factset_db_rows,
    fetch_latest_earnings_insight,
)
from indexval.adapters.hsi import (
    fetch_hsi_constituents,
    fetch_hsi_index_history,
)
from indexval.adapters.nasdaq import (
    fetch_nasdaq_history,
    fetch_nasdaq_history_curl,
    fetch_nasdaq_screener,
)
from indexval.adapters.qqq import fetch_qqq_holdings
from indexval.adapters.rates import fetch_eastmoney_yields
from indexval.adapters.sina import fetch_sina_vix
from indexval.adapters.ssga import fetch_spy_holdings
from indexval.compute.pipeline import IndexAnalysis, analyze_index
from indexval.config import (
    ALLOWED_METHODS,
    ConfigError,
    Settings,
    load_indices,
    load_settings,
    select_indices,
)
from indexval.store import db
from indexval.store.raw import archive_bytes, archive_json
from indexval.viz.report import build_report

LOGGER = logging.getLogger("indexval")


def _configure_logging(verbose: bool = False) -> None:
    """配置日志格式。

    Args:
        verbose: 是否输出 DEBUG 日志。

    Returns:
        None
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _load_config(args: argparse.Namespace) -> tuple[Settings, list[Any]]:
    """从命令行参数加载配置。

    Args:
        args: argparse 命名空间。

    Returns:
        (Settings, 指数配置列表)。
    """
    settings = load_settings(args.settings)
    indices = load_indices(args.indices_file)
    return settings, indices


def _selected_indices(args: argparse.Namespace, indices: Sequence[Any]) -> list[Any]:
    """根据命令行参数筛选指数。

    Args:
        args: argparse 命名空间（含 indices/include_disabled）。
        indices: 全部指数配置。

    Returns:
        选中的指数列表。
    """
    ids = args.indices.split(",") if getattr(args, "indices", None) else None
    return select_indices(
        indices,
        ids=ids,
        include_disabled=bool(getattr(args, "include_disabled", False)),
    )


def _export_processed(analysis: IndexAnalysis, settings: Settings) -> None:
    """把计算后的历史序列与最新指标保存到 data/processed。

    Args:
        analysis: 单指数分析。
        settings: 全局配置。

    Returns:
        None
    """
    target = settings.project.data_dir / "processed"
    target.mkdir(parents=True, exist_ok=True)
    history_path = target / f"{analysis.index.id}_history.parquet"
    analysis.history.to_parquet(history_path, index=False)
    latest_path = target / f"{analysis.index.id}_latest.json"
    latest_path.write_text(
        json.dumps(
            {key: (str(value) if isinstance(value, (datetime, date)) else value)
             for key, value in analysis.latest.items()},
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )


def _danjuan_latest_frame(
    detail: dict[str, Any],
    official: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """把蛋卷当前估值转换为 latest_valuation 表的一行。

    中证指数已有官方 PE1/PE2 时优先保留官方值，只用蛋卷补缺失的股息率；
    没有官方值时（美股/港股/创业板）使用蛋卷的 PE 与股息率。

    Args:
        detail: `parse_danjuan_detail` 的返回值。
        official: 可选的官方最新估值字典（date/pe1/pe2/dy1/dy2）。

    Returns:
        DataFrame，列 date/pe1/pe2/dy1/dy2。
    """
    official = official or {}
    value_date = official.get("date") or detail.get("date")
    if value_date is None or pd.isna(value_date):
        value_date = pd.Timestamp.today().normalize()
    pe1 = official.get("pe1")
    if pe1 is None:
        pe1 = detail.get("pe")
    dy1 = official.get("dy1")
    if dy1 is None:
        dy1 = detail.get("dy_pct")
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp(value_date),
                "pe1": pe1,
                "pe2": official.get("pe2"),
                "dy1": dy1,
                "dy2": official.get("dy2"),
            }
        ]
    )


def _fetch_danjuan_supplement(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    index_cfg: Any,
) -> dict[str, Any]:
    """抓取蛋卷 PE/PB/ROE 历史与当前估值，写入本地。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。
        index_cfg: 指数配置（需有 danjuan_code）。

    Returns:
        蛋卷当前估值字典。

    Raises:
        DataSourceError: 蛋卷接口失败。
    """
    code = index_cfg.danjuan_code or index_cfg.index_code
    detail, history, raw = fetch_danjuan_valuation(client, code)
    count = db.upsert_index_fundamentals(conn, index_cfg.id, history, source="danjuan")
    archive_json(
        settings.project.data_dir,
        "danjuan",
        f"{code}_valuation",
        raw,
    )
    LOGGER.info("  蛋卷 PB/ROE：%s 行（%s）", count, code)
    return detail


def _fetch_price_history(
    client: HttpClient,
    index_cfg: Any,
    today: date,
) -> tuple[pd.DataFrame, Any]:
    """按配置的价格源抓取指数日频收盘价。

    Args:
        client: HTTP 客户端。
        index_cfg: 指数配置（需有 price_provider/price_code）。
        today: 结束日期。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/close。

    Raises:
        DataSourceError: 价格源未配置或请求失败。
    """
    provider = index_cfg.price_provider
    code = index_cfg.price_code or index_cfg.index_code
    if provider == "cni":
        return fetch_cni_index_history(client, code, index_cfg.start_date, today)
    if provider == "nasdaq":
        # Nasdaq 对普通 requests 读超时较常见（GitHub Actions 上尤其明显），
        # 优先用 curl_cffi 模拟 Chrome；失败再退回 requests。
        try:
            return fetch_nasdaq_history_curl(
                code,
                index_cfg.start_date,
                today,
                asset_class=index_cfg.price_asset_class,
                timeout=client.timeout_seconds,
            )
        except DataSourceError as exc:
            LOGGER.warning(
                "%s: Nasdaq curl_cffi 抓取失败，改用 requests 重试: %s",
                index_cfg.name,
                exc,
            )
            return fetch_nasdaq_history(
                client,
                code,
                index_cfg.start_date,
                today,
                asset_class=index_cfg.price_asset_class,
            )
    if provider == "hsi":
        return fetch_hsi_index_history(client, code, index_cfg.start_date, today)
    if provider == "eastmoney":
        return fetch_eastmoney_history(client, code, index_cfg.start_date, today)
    raise DataSourceError(
        f"{index_cfg.name}: 未实现的价格源 {provider!r}（price_code={code}）"
    )


def _fetch_volume_proxy(
    client: HttpClient,
    index_cfg: Any,
    today: date,
) -> tuple[pd.DataFrame, Any]:
    """抓取成交量代理（用于 NDX 等指数本身没有成交量数据的情况）。

    Args:
        client: HTTP 客户端。
        index_cfg: 指数配置（需有 volume_provider/volume_code）。
        today: 结束日期。

    Returns:
        (DataFrame, 原始 JSON)：DataFrame 列 date/volume。

    Raises:
        DataSourceError: 未实现的价格源或抓取失败。
    """
    provider = index_cfg.volume_provider
    code = index_cfg.volume_code or index_cfg.index_code
    if provider == "nasdaq":
        try:
            frame, raw = fetch_nasdaq_history_curl(
                code,
                index_cfg.start_date,
                today,
                asset_class=index_cfg.volume_asset_class,
                timeout=client.timeout_seconds,
            )
        except DataSourceError as exc:
            LOGGER.warning(
                "%s: Nasdaq 成交量代理 curl_cffi 抓取失败，改用 requests: %s",
                index_cfg.name,
                exc,
            )
            frame, raw = fetch_nasdaq_history(
                client,
                code,
                index_cfg.start_date,
                today,
                asset_class=index_cfg.volume_asset_class,
            )
    elif provider == "cni":
        frame, raw = fetch_cni_index_history(
            client, code, index_cfg.start_date, today
        )
    elif provider == "hsi":
        frame, raw = fetch_hsi_index_history(
            client, code, index_cfg.start_date, today
        )
    elif provider == "eastmoney":
        frame, raw = fetch_eastmoney_history(
            client, code, index_cfg.start_date, today
        )
    else:
        raise DataSourceError(
            f"{index_cfg.name}: 未实现的成交量源 {provider!r}（volume_code={code}）"
        )
    if "volume" not in frame.columns:
        raise DataSourceError(f"{index_cfg.name}: 成交量源没有 volume 列")
    return frame[["date", "volume"]].dropna(subset=["date"]).reset_index(drop=True), raw


def _fetch_csindex_index(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    index_cfg: Any,
    today: date,
    no_weights: bool,
) -> None:
    """抓取一个中证指数（行情、全收益、最新估值、权重、蛋卷 PB/ROE）。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。
        index_cfg: 指数配置。
        today: 结束日期。
        no_weights: 是否跳过当前权重。

    Returns:
        None

    Raises:
        DataSourceError/ValueError/OSError: 核心数据抓取失败。
    """
    LOGGER.info("抓取 %s（%s）...", index_cfg.name, index_cfg.index_code)
    daily, raw = fetch_index_perf(
        client,
        index_cfg.index_code,
        index_cfg.start_date,
        today,
    )
    archive_json(
        settings.project.data_dir,
        "csindex",
        f"perf_{index_cfg.index_code}",
        raw,
    )
    count = db.upsert_index_daily(conn, index_cfg.id, daily)
    LOGGER.info("  行情/PE：%s 行", count)

    if index_cfg.asset_class == "bond":
        # 债券指数：无 PE/估值文件/成分权重，估值用 10Y 收益率分位
        LOGGER.info("  债券指数：跳过估值文件与权重（估值用 10Y 收益率分位）")
        return

    if index_cfg.total_return_code:
        tr_daily, tr_raw = fetch_index_perf(
            client,
            index_cfg.total_return_code,
            index_cfg.start_date,
            today,
        )
        archive_json(
            settings.project.data_dir,
            "csindex",
            f"perf_tr_{index_cfg.total_return_code}",
            tr_raw,
        )
        tr_count = db.upsert_index_total_return(conn, index_cfg.id, tr_daily)
        LOGGER.info("  全收益指数（%s）：%s 行", index_cfg.total_return_code, tr_count)

    indicator, content = fetch_indicator(client, index_cfg.index_code)
    archive_bytes(
        settings.project.data_dir,
        "csindex",
        f"indicator_{index_cfg.index_code}",
        content,
        suffix=".xls",
    )
    db.upsert_latest_valuation(conn, index_cfg.id, indicator)
    LOGGER.info("  最新估值：%s 行", len(indicator))

    if index_cfg.danjuan_code:
        try:
            detail = _fetch_danjuan_supplement(client, conn, settings, index_cfg)
            official = db.load_latest_valuation(conn, index_cfg.id)
            if official is None or official.get("dy1") is None:
                db.upsert_latest_valuation(
                    conn,
                    index_cfg.id,
                    _danjuan_latest_frame(detail, official),
                    source="danjuan",
                )
        except (DataSourceError, ValueError, OSError) as exc:
            LOGGER.warning("  %s 的蛋卷 PB/ROE 补充失败: %s", index_cfg.name, exc)

    if not no_weights:
        weights, weight_content = fetch_weights(client, index_cfg.index_code)
        archive_bytes(
            settings.project.data_dir,
            "csindex",
            f"weights_{index_cfg.index_code}",
            weight_content,
            suffix=".xls",
        )
        try:
            weights = _enrich_cn_industries(client, conn, weights)
            hit = int(weights["industry"].notna().sum())
            LOGGER.info("  行业分类：命中 %s/%s（含缓存）", hit, len(weights))
        except (DataSourceError, ValueError, OSError) as exc:
            LOGGER.warning("  %s 的行业分类抓取失败: %s", index_cfg.name, exc)
        weight_count = db.upsert_weights(conn, index_cfg.id, weights)
        LOGGER.info("  当前权重：%s 行", weight_count)


def _normalize_holdings(frame: pd.DataFrame, exchange: str) -> pd.DataFrame:
    """把不同来源的持仓转换为 index_weights 标准列。

    Args:
        frame: 原始持仓 DataFrame。
        exchange: 默认交易所标签（CN/US/HK）。

    Returns:
        DataFrame，列：date、stock_code、stock_name、exchange、weight。
    """
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["date", "stock_code", "stock_name", "exchange", "weight"])
    stock_code = frame["stock_code"] if "stock_code" in frame.columns else frame.get("ticker")
    stock_name = frame["stock_name"] if "stock_name" in frame.columns else frame.get("issuer_name")
    weight = frame["weight"] if "weight" in frame.columns else frame.get("weight_pct")
    if stock_code is None or stock_name is None or weight is None:
        raise ValueError("持仓数据缺少 stock_code/stock_name/weight")
    result = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["date"], errors="coerce"),
            "stock_code": stock_code.astype(str),
            "stock_name": stock_name.astype(str),
            "exchange": frame["exchange"] if "exchange" in frame.columns else exchange,
            "weight": pd.to_numeric(weight, errors="coerce"),
        }
    )
    if "industry" in frame.columns:
        result["industry"] = frame["industry"].astype(str).replace(
            {"": None, "nan": None, "None": None, "-": None}
        )
    return result.dropna(subset=["date", "stock_code"])


def _fetch_holdings_for_index(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    index_cfg: Any,
) -> int:
    """抓取非中证指数的持仓权重。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。
        index_cfg: 指数配置。

    Returns:
        写入的持仓行数；未配置来源时返回 0。
    """
    index_id = index_cfg.id
    if index_id == "chinext":
        frame, content = fetch_cni_full_constituents(client, index_cfg.index_code)
        archive_bytes(
            settings.project.data_dir,
            "cni",
            f"cons_{index_cfg.index_code}",
            content,
            suffix=".xls",
        )
        source = "cni"
    elif index_id == "ndx100":
        frame, raw = fetch_qqq_holdings()
        archive_json(settings.project.data_dir, "qqq", "holdings", raw)
        source = "qqq"
    elif index_id == "sp500":
        frame, content = fetch_spy_holdings(client)
        archive_bytes(settings.project.data_dir, "ssga", "spy_holdings", content, suffix=".xlsx")
        source = "ssga"
    elif index_id == "hstech":
        frame, content = fetch_hsi_constituents(client)
        archive_bytes(settings.project.data_dir, "hsi", "hstech_holdings", content, suffix=".pdf")
        source = "hsi"
    else:
        return 0

    exchange = "CN" if index_id == "chinext" else ("HK" if index_id == "hstech" else "US")
    normalized = _normalize_holdings(frame, exchange=exchange)
    if index_id in {"sp500", "ndx100"}:
        try:
            normalized = _enrich_us_sectors(client, conn, index_id, normalized)
            hit = int(normalized["industry"].notna().sum())
            LOGGER.info("  美股行业（Nasdaq）：命中 %s/%s", hit, len(normalized))
        except Exception as exc:  # noqa: BLE001 - 行业是补充数据，失败不致命
            LOGGER.warning("  %s 的 Nasdaq 行业抓取失败: %s", index_id, exc)
    count = db.upsert_weights(conn, index_id, normalized, source=source)
    LOGGER.info("  持仓权重：%s 行（%s）", count, source)
    return count


def _fetch_danjuan_index(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    index_cfg: Any,
    today: date,
) -> None:
    """抓取一个以蛋卷为估值源的指数（价格 + PE/PB/ROE + 当前股息率）。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。
        index_cfg: 指数配置。
        today: 结束日期。

    Returns:
        None

    Raises:
        DataSourceError/ValueError/OSError: 抓取失败。
    """
    provider = index_cfg.price_provider
    LOGGER.info(
        "抓取 %s（估值=danjuan %s，价格=%s %s）...",
        index_cfg.name,
        index_cfg.danjuan_code,
        provider,
        index_cfg.price_code,
    )
    price, price_raw = _fetch_price_history(client, index_cfg, today)
    if price.empty:
        raise DataSourceError(f"{index_cfg.name}: 价格源返回空数据")

    if index_cfg.volume_provider:
        try:
            volume, volume_raw = _fetch_volume_proxy(client, index_cfg, today)
            archive_json(
                settings.project.data_dir,
                str(index_cfg.volume_provider),
                f"{index_cfg.volume_code}_volume",
                volume_raw,
            )
            price = price.drop(columns=["volume"], errors="ignore")
            volume = volume.rename(columns={"volume": "volume_proxy"})
            price = pd.merge_asof(
                price.sort_values("date"),
                volume.sort_values("date"),
                on="date",
                direction="backward",
            )
            price = price.rename(columns={"volume_proxy": "volume"})
            LOGGER.info("  成交量代理：%s（%s 行）", index_cfg.volume_code, len(volume))
        except (DataSourceError, ValueError, OSError) as exc:
            LOGGER.warning("  %s 成交量代理失败，继续无成交量: %s", index_cfg.name, exc)

    archive_json(
        settings.project.data_dir,
        str(provider),
        f"{index_cfg.price_code or index_cfg.index_code}_daily",
        price_raw,
    )
    count = db.upsert_index_daily(conn, index_cfg.id, price, source=str(provider))
    LOGGER.info("  行情：%s 行（%s ~ %s）", count, price["date"].min().date(), price["date"].max().date())

    if index_cfg.total_return_code:
        if provider == "cni":
            tr_daily, tr_raw = fetch_cni_index_history(
                client,
                index_cfg.total_return_code,
                index_cfg.start_date,
                today,
            )
        elif provider == "hsi":
            tr_daily, tr_raw = fetch_hsi_index_history(
                client,
                index_cfg.total_return_code,
                index_cfg.start_date,
                today,
            )
        elif provider == "nasdaq":
            tr_daily, tr_raw = fetch_nasdaq_history(
                client,
                index_cfg.total_return_code,
                index_cfg.start_date,
                today,
            )
        else:
            tr_daily, tr_raw = pd.DataFrame(), {}
        if not tr_daily.empty:
            archive_json(
                settings.project.data_dir,
                str(provider),
                f"{index_cfg.total_return_code}_total_return",
                tr_raw,
            )
            tr_count = db.upsert_index_total_return(conn, index_cfg.id, tr_daily)
            LOGGER.info("  全收益指数（%s）：%s 行", index_cfg.total_return_code, tr_count)
        else:
            LOGGER.warning("  %s 的全收益指数未取得数据", index_cfg.name)

    detail = _fetch_danjuan_supplement(client, conn, settings, index_cfg)
    db.upsert_latest_valuation(
        conn,
        index_cfg.id,
        _danjuan_latest_frame(detail),
        source="danjuan",
    )
    try:
        _fetch_holdings_for_index(client, conn, settings, index_cfg)
    except (DataSourceError, ValueError, OSError) as exc:
        LOGGER.warning("  %s 的持仓抓取失败: %s", index_cfg.name, exc)


def _merge_fundamentals(
    daily: pd.DataFrame,
    fundamentals: pd.DataFrame,
) -> pd.DataFrame:
    """把周频 PE/PB/ROE 按“向后取值”合并到日频行情。

    使用 merge_asof(direction="backward") 保证不使用未来数据；官方日频 PE
    优先保留，只有缺失时才用蛋卷 PE 填充。PB/ROE 直接作为新列。

    Args:
        daily: 日频行情（date/close/pe_ttm/cons_number）。
        fundamentals: 周频估值（date/pe_ttm/pb/roe）。

    Returns:
        合并后的 DataFrame。
    """
    if fundamentals is None or fundamentals.empty:
        return daily
    left = daily.copy()
    left["date"] = pd.to_datetime(left["date"]).astype("datetime64[ns]")
    right = fundamentals.copy()
    right["date"] = pd.to_datetime(right["date"]).astype("datetime64[ns]")
    right = right.sort_values("date").drop_duplicates(subset=["date"], keep="last")
    right = right.rename(columns={"pe_ttm": "pe_fund", "pb": "pb_fund", "roe": "roe_fund"})
    merged = pd.merge_asof(
        left.sort_values("date"),
        right,
        on="date",
        direction="backward",
    )
    if "pe_ttm" not in merged.columns:
        merged["pe_ttm"] = np.nan
    merged["pe_ttm"] = pd.to_numeric(merged["pe_ttm"], errors="coerce").fillna(
        pd.to_numeric(merged.get("pe_fund"), errors="coerce")
    )
    for target, source in (("pb", "pb_fund"), ("roe", "roe_fund")):
        values = pd.to_numeric(merged.get(source), errors="coerce")
        if target in merged.columns:
            merged[target] = pd.to_numeric(merged[target], errors="coerce").fillna(values)
        else:
            merged[target] = values
    return merged.drop(columns=[c for c in ("pe_fund", "pb_fund", "roe_fund") if c in merged.columns])


_CSI_INDUSTRY_GROWTH_CODES = {
    "000986": "能源",
    "000987": "材料",
    "000988": "工业",
    "000989": "可选消费",
    "000990": "主要消费",
    "000991": "医药",
    "000992": "金融",
    "000993": "信息",
    "000994": "电信",
    "000995": "公用",
}


def _fetch_cn_industry_growth(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    max_per_run: int = 3,
) -> None:
    """抓取中证全指一级行业指数的历史盈利增速（新兴市场行业增速来源）。

    每个行业指数一次 index-perf 请求；为不挤占中证官网每日配额，
    每轮最多抓 max_per_run 个、只补没有数据或超过 30 天未更新的行业。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。
        max_per_run: 每轮最多抓取的行业数。

    Returns:
        None
    """
    existing = db.load_industry_growth(conn)
    have = dict(zip(existing["industry_code"], existing["updated_at"])) if not existing.empty else {}
    stale_before = pd.Timestamp(date.today() - timedelta(days=30))
    todo = [
        code
        for code in _CSI_INDUSTRY_GROWTH_CODES
        if code not in have or have[code] is None or have[code] < stale_before
    ]
    rows = []
    for code in todo[:max_per_run]:
        try:
            frame, raw = fetch_index_perf(client, code, "2011-01-01", date.today())
            archive_json(settings.project.data_dir, "csindex", f"perf_ind_{code}", raw)
        except DataSourceError as exc:
            LOGGER.warning("  行业增速（%s）抓取失败: %s", code, exc)
            continue
        implied = frame["close"] / frame["pe_ttm"]
        valid = implied.dropna().reset_index(drop=True)
        if len(valid) < 252 * 5:
            LOGGER.warning("  行业增速（%s）历史不足，跳过", code)
            continue
        # 10 年窗口（至少 5 年数据）
        lookback = min(2520, len(valid) - 1)
        target = float(valid.iloc[-1])
        base = float(valid.iloc[-1 - lookback])
        years = max(lookback / 252.0, 1.0)
        growth = (target / base) ** (1.0 / years) - 1.0
        growth = float(np.clip(growth * 100.0, 0.0, 15.0))
        rows.append(
            {
                "industry_code": code,
                "growth_pct": growth,
                "n_years": years,
                "updated_at": pd.Timestamp(frame["date"].max()).date(),
            }
        )
        LOGGER.info(
            "  行业增速：%s（%s）10Y CAGR %.2f%%",
            code,
            _CSI_INDUSTRY_GROWTH_CODES[code],
            growth,
        )
    if rows:
        db.upsert_industry_growth(conn, pd.DataFrame(rows))
    remaining = [c for c in todo if c not in [r["industry_code"] for r in rows]]
    if remaining:
        LOGGER.info("  行业增速：剩余 %s 个下次补齐", len(remaining))


def _fetch_external_references(
    client: HttpClient,
    conn: Any,
    settings: Settings,
) -> None:
    """抓取外部参考数据（Damodaran 行业指标 + FactSet 周报）。

    属于补充数据，失败只记录警告，不影响主流程退出码。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        settings: 全局配置。

    Returns:
        None
    """
    try:
        metrics, files = fetch_damodaran_metrics(client)
        for name, content in files.items():
            archive_bytes(
                settings.project.data_dir,
                "damodaran",
                name.rsplit(".", 1)[0],
                content,
                suffix=".xls",
            )
        count = db.upsert_industry_metrics(conn, metrics)
        updated = (
            metrics["updated_at"].max().date()
            if not metrics.empty and metrics["updated_at"].notna().any()
            else "?"
        )
        LOGGER.info("Damodaran 行业指标：写入 %s 行（更新于 %s）", count, updated)
    except (DataSourceError, ValueError) as exc:
        LOGGER.warning("Damodaran 行业指标抓取失败: %s", exc)
    try:
        _fetch_cn_industry_growth(client, conn, settings)
    except Exception as exc:  # noqa: BLE001 - 补充数据不阻断主流程
        LOGGER.warning("中证行业增速抓取失败: %s", exc)
    try:
        result, content, url = fetch_latest_earnings_insight(client)
        archive_bytes(
            settings.project.data_dir,
            "factset",
            f"earnings_insight_{result.get('report_date')}",
            content,
            suffix=".pdf",
        )
        count = db.upsert_external_valuation(conn, factset_db_rows(result))
        LOGGER.info(
            "FactSet 周报（%s，%s）：写入 %s 条外部估值",
            result.get("report_date"),
            url,
            count,
        )
    except (DataSourceError, ValueError) as exc:
        LOGGER.warning("FactSet 周报抓取失败: %s", exc)
    try:
        vix = fetch_sina_vix(client)
        rows = [
            {
                "source": "vix",
                "name": "vix_close",
                "label": "VIX 恐慌指数",
                "value": vix.get("price"),
                "as_of": vix.get("quote_date"),
            },
            {
                "source": "vix",
                "name": "vix_change_pct",
                "label": "VIX 日涨跌幅(%)",
                "value": vix.get("change_pct"),
                "as_of": vix.get("quote_date"),
            },
        ]
        count = db.upsert_external_valuation(conn, rows)
        LOGGER.info(
            "VIX 恐慌指数：%s（%s，写入 %s 条）",
            vix.get("price"),
            vix.get("quote_date"),
            count,
        )
    except (DataSourceError, ValueError) as exc:
        LOGGER.warning("VIX 抓取失败: %s", exc)


def _enrich_us_sectors(
    client: HttpClient,
    conn: Any,
    index_id: str,
    holdings: pd.DataFrame,
) -> pd.DataFrame:
    """给美股持仓补 GICS 行业（Nasdaq 全市场筛选器批量接口 + 本地缓存）。

    批量接口一次返回全部美股约 7000 只的行业，基本一轮就全部命中；
    个别缺失的股票再用个股 summary 兜底（限少量，避免接口抖动时拖慢）。
    同时用缓存修补该指数历史快照中缺失的行业。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        index_id: 指数 id（用于修补历史快照）。
        holdings: 标准化持仓（stock_code 为 ticker）。

    Returns:
        带 industry 列的持仓；抓取失败的部分行业为空。
    """
    if holdings is None or holdings.empty:
        return holdings
    tickers = sorted(
        {str(t).upper() for t in holdings["stock_code"].dropna().astype(str)}
    )
    cached = db.load_stock_sectors(conn, tickers)
    have = set(cached["ticker"].astype(str)) if not cached.empty else set()
    missing = [t for t in tickers if t not in have]
    if missing:
        try:
            screener = fetch_nasdaq_screener(client)
            wanted = screener[screener["ticker"].isin(missing)]
            if not wanted.empty:
                db.upsert_stock_sectors(conn, wanted)
                LOGGER.info(
                    "  美股行业（批量）：命中 %s/%s", len(wanted), len(missing)
                )
        except (DataSourceError, ValueError) as exc:
            LOGGER.warning("  Nasdaq 筛选器抓取失败，改用逐个查询: %s", exc)
    cached = db.load_stock_sectors(conn, tickers)
    have = set(cached["ticker"].astype(str)) if not cached.empty else set()
    still_missing = [t for t in tickers if t not in have]
    if still_missing:
        # 兜底：逐个查 summary；单票失败即放弃该票（不重试，避免接口抖动拖慢）
        fallback_client = HttpClient(
            timeout_seconds=10.0,
            retries=0,
            rate_limit_seconds=0.2,
        )
        fetched: list[dict[str, str]] = []
        for position, ticker in enumerate(still_missing[:50], 1):
            info = fetch_nasdaq_stock_sector(fallback_client, ticker)
            if info.get("sector"):
                fetched.append(info)
        if fetched:
            db.upsert_stock_sectors(
                conn,
                pd.DataFrame(fetched, columns=["ticker", "sector", "industry"]),
            )
            LOGGER.info("  美股行业（逐个兜底）：命中 %s", len(fetched))
        if len(still_missing) > len(fetched):
            LOGGER.info(
                "  美股行业：仍缺 %s 只（下次抓取重试）",
                len(still_missing) - len(fetched),
            )
    cached = db.load_stock_sectors(conn, tickers)
    if cached.empty:
        return holdings
    # 用缓存修补同一指数历史快照中缺失的行业（旧代码写入的快照没有行业列）。
    cached_register = cached[cached["sector"].notna() & (cached["sector"] != "")]
    if not cached_register.empty:
        conn.register("_sector_cache", cached_register)
        conn.execute(
            """
            UPDATE index_weights SET industry = s.sector, fetched_at = now()
            FROM _sector_cache s
            WHERE index_weights.index_id = ?
              AND (index_weights.industry IS NULL OR index_weights.industry = '')
              AND upper(index_weights.stock_code) = upper(s.ticker)
            """,
            [str(index_id)],
        )
    merged = holdings.merge(
        cached.rename(columns={"ticker": "stock_code"}),
        on="stock_code",
        how="left",
    )
    merged["industry"] = merged["sector"].where(
        merged["sector"].notna(), merged["industry"]
    )
    return merged.drop(columns=["sector"])


def _enrich_cn_industries(
    client: HttpClient,
    conn: Any,
    weights: pd.DataFrame,
    batch_size: int = 30,
) -> pd.DataFrame:
    """给 A 股成分补行业（东方财富 f100，带本地缓存、逐批容错）。

    东方财富对连续请求限流很凶；本函数把行业结果缓存到 stock_industry，
    每批独立 try，被封时中断并保留已成功批次，下次抓取继续补齐。

    Args:
        client: HTTP 客户端。
        conn: DuckDB 连接。
        weights: 中证权重（stock_code 等列，无 industry）。
        batch_size: 每批请求的股票数。

    Returns:
        带 industry 列的权重。

    Raises:
        DataSourceError: 缓存为空且首批就失败。
    """
    codes = sorted({str(code) for code in weights["stock_code"].dropna().astype(str)})
    cached = db.load_stock_industries(conn, codes)
    have = set(cached["stock_code"].astype(str)) if not cached.empty else set()
    missing = [code for code in codes if code not in have]
    fetched_total = 0
    if missing:
        for start in range(0, len(missing), batch_size):
            batch = missing[start : start + batch_size]
            try:
                frame = fetch_stock_industries(client, batch, batch_size=batch_size)
            except DataSourceError:
                LOGGER.warning(
                    "  行业分类中断：已缓存 %s 只，剩余 %s 只下次补齐",
                    fetched_total,
                    len(missing) - fetched_total,
                )
                break
            if not frame.empty:
                db.upsert_stock_industries(conn, frame)
                fetched_total += len(frame)
    cached = db.load_stock_industries(conn, codes)
    if cached.empty:
        raise DataSourceError("行业分类缓存为空")
    merged = weights.merge(cached, on="stock_code", how="left")
    return merged


def _fetch_etf_index(
    client: HttpClient,
    conn: Any,
    settings: Settings,
    index_cfg: Any,
    today: date,
) -> None:
    """抓取美股 ETF：Nasdaq 行情 + 发行商当前估值快照。

    Args:
        client: HTTP 客户端（保留给统一签名；ETF 行情走 curl_cffi）。
        conn: DuckDB 连接。
        settings: 全局配置。
        index_cfg: 指数配置（provider=etf）。
        today: 结束日期。

    Returns:
        None

    Raises:
        DataSourceError: 行情抓取失败。
    """
    symbol = index_cfg.price_code or index_cfg.index_code
    LOGGER.info("抓取 %s（ETF %s）...", index_cfg.name, symbol)
    price, raw = fetch_nasdaq_history_curl(
        symbol,
        index_cfg.start_date,
        today,
        asset_class=index_cfg.price_asset_class or "etf",
    )
    if price.empty:
        raise DataSourceError(f"{index_cfg.name}: Nasdaq 行情为空")
    archive_json(settings.project.data_dir, "nasdaq", f"{symbol}_daily", raw)
    count = db.upsert_index_daily(conn, index_cfg.id, price, source="nasdaq")
    LOGGER.info(
        "  行情：%s 行（%s ~ %s）",
        count,
        price["date"].min().date(),
        price["date"].max().date(),
    )
    try:
        snapshot = fetch_etf_snapshot(index_cfg.index_code)
    except (DataSourceError, ValueError, OSError) as exc:
        LOGGER.warning("  %s 的估值快照抓取失败: %s", index_cfg.name, exc)
        snapshot = None
    if snapshot:
        db.upsert_etf_valuation(conn, index_cfg.id, snapshot)
        LOGGER.info(
            "  估值快照：PE=%s PB=%s 股息率=%s%%（%s，%s）",
            snapshot.get("pe"),
            snapshot.get("pb"),
            snapshot.get("dividend_yield_pct"),
            snapshot.get("as_of"),
            snapshot.get("source"),
        )
    try:
        dividends = fetch_etf_dividends(index_cfg.index_code)
        count = db.upsert_etf_dividends(conn, index_cfg.id, dividends)
        LOGGER.info(
            "  分红历史：%s 条（%s ~ %s）",
            count,
            dividends["date"].min().date(),
            dividends["date"].max().date(),
        )
    except (DataSourceError, ValueError, OSError) as exc:
        LOGGER.warning("  %s 的分红历史抓取失败: %s", index_cfg.name, exc)


def cmd_fetch(args: argparse.Namespace) -> int:
    """执行抓取并写入本地数据库。

    Args:
        args: argparse 命名空间。

    Returns:
        进程退出码：0 全部成功；1 存在失败。
    """
    settings, indices = _load_config(args)
    selected = _selected_indices(args, indices)
    if not selected:
        LOGGER.warning("没有选中的指数")
        return 1

    client = HttpClient(
        timeout_seconds=settings.fetch.timeout_seconds,
        retries=settings.fetch.retries,
        user_agent=settings.fetch.user_agent,
        rate_limit_seconds=settings.fetch.rate_limit_seconds,
    )
    conn = db.connect(settings.project.db_path)
    db.init_schema(conn)
    # 按数据新鲜度重排抓取顺序：没有数据的指数最先，其次数据最旧的先抓。
    # 数据源（如中证官网）有每日配额时，保证新指数/落后指数先被补上，
    # 而不是固定顺序下排尾的指数永远轮不到。
    last_dates = {
        str(row[0]): row[1]
        for row in conn.execute(
            "SELECT index_id, MAX(date) FROM index_daily GROUP BY index_id"
        ).fetchall()
    }
    selected = sorted(
        selected,
        key=lambda item: (
            0 if item.id not in last_dates else 1,
            last_dates.get(item.id, date.min),
        ),
    )
    today = date.today()
    failures = 0

    # 利率：从最早指数起始日开始，覆盖所有回看窗口
    rate_start = min(item.start_date for item in selected)
    try:
        rates_frame, raw_pages = fetch_eastmoney_yields(client, start_date=rate_start)
        archive_json(settings.project.data_dir, "eastmoney", "treasury_yield", raw_pages)
        count = db.upsert_rates(conn, rates_frame)
        LOGGER.info("利率：写入 %s 行（%s ~ %s）", count, rate_start, today)
    except (DataSourceError, ValueError) as exc:
        failures += 1
        LOGGER.error("利率抓取失败: %s", exc)

    # 外部参考：Damodaran 行业指标 + FactSet 周报（补充数据，失败不致命）
    try:
        _fetch_external_references(client, conn, settings)
    except Exception as exc:  # noqa: BLE001 - 补充数据不阻断主流程
        LOGGER.warning("外部参考数据抓取失败: %s", exc)

    csindex_blocked = False
    skipped_csindex: list[str] = []
    for index_cfg in selected:
        if index_cfg.provider == "csindex" and csindex_blocked:
            # 中证官网按 IP 有每日配额（约 7–10 个 index-perf 请求），一旦返回 403
            # WAF 拦截页，本轮不再尝试其余中证指数，把时间留给其他数据源；
            # 下次运行（新的 runner IP）按“数据最旧优先”继续补齐。
            skipped_csindex.append(index_cfg.name)
            LOGGER.info("跳过 %s：本轮中证官网已触发 WAF 403 限流", index_cfg.name)
            continue
        try:
            if index_cfg.provider == "csindex":
                _fetch_csindex_index(
                    client,
                    conn,
                    settings,
                    index_cfg,
                    today,
                    no_weights=bool(getattr(args, "no_weights", False)),
                )
            elif index_cfg.provider == "danjuan":
                _fetch_danjuan_index(client, conn, settings, index_cfg, today)
            elif index_cfg.provider == "etf":
                _fetch_etf_index(client, conn, settings, index_cfg, today)
            else:
                LOGGER.info(
                    "跳过 %s：provider=%s 尚未实现", index_cfg.name, index_cfg.provider
                )
        except Exception as exc:  # noqa: BLE001 - 单个指数失败不阻断其余指数
            failures += 1
            LOGGER.error("  %s 抓取失败: %s", index_cfg.name, exc)
            if (
                index_cfg.provider == "csindex"
                and "403" in str(exc)
                and "csindex.com.cn" in str(exc)
            ):
                csindex_blocked = True

    conn.close()
    if skipped_csindex:
        LOGGER.info(
            "因中证官网限流跳过 %s 个指数（%s），下次运行会优先补齐",
            len(skipped_csindex),
            "、".join(skipped_csindex),
        )
    if failures:
        LOGGER.warning("抓取完成，但有 %s 个任务失败", failures)
        return 1
    LOGGER.info("抓取完成")
    return 0


def _load_analyses(
    settings: Settings,
    indices: Sequence[Any],
) -> list[IndexAnalysis]:
    """从本地数据库加载并计算所有可用指数。

    Args:
        settings: 全局配置。
        indices: 选中的指数配置。

    Returns:
        分析结果列表（跳过没有数据的指数）。
    """
    conn = db.connect(settings.project.db_path)
    db.init_schema(conn)
    try:
        available = set(db.available_daily_indices(conn))
        industry_metrics = db.load_industry_metrics(conn)
        industry_growth = db.load_industry_growth(conn)
        if industry_metrics.empty:
            LOGGER.warning(
                "本地没有 Damodaran 行业数据（先运行 fetch），行业等效合理 PE 不可用"
            )
        analyses: list[IndexAnalysis] = []
        for index_cfg in indices:
            if index_cfg.id not in available:
                LOGGER.warning("跳过 %s：本地没有行情数据，请先运行 fetch", index_cfg.name)
                continue
            daily = db.load_index_daily(conn, index_cfg.id)
            start = daily["date"].min().strftime("%Y-%m-%d") if not daily.empty else None
            fundamentals = db.load_index_fundamentals(conn, index_cfg.id, start=start)
            daily = _merge_fundamentals(daily, fundamentals)
            rates = db.load_rates(conn, start=start)
            total_return = db.load_index_total_return(conn, index_cfg.id, start=start)
            official = db.load_latest_valuation(conn, index_cfg.id)
            holdings = db.load_weights(conn, index_cfg.id)
            etf_snapshot = (
                db.load_etf_valuation(conn, index_cfg.id)
                if index_cfg.asset_class == "etf"
                else None
            )
            etf_dividends = (
                db.load_etf_dividends(conn, index_cfg.id)
                if index_cfg.asset_class == "etf"
                else None
            )
            try:
                analysis = analyze_index(
                    index_cfg,
                    daily,
                    rates,
                    settings,
                    official,
                    total_return,
                    holdings,
                    industry_metrics,
                    industry_growth,
                    etf_snapshot=etf_snapshot,
                    etf_dividends=etf_dividends,
                )
            except ValueError as exc:
                LOGGER.error("计算 %s 失败: %s", index_cfg.name, exc)
                continue
            analyses.append(analysis)
            _export_processed(analysis, settings)
        return analyses
    finally:
        conn.close()


def cmd_report(args: argparse.Namespace) -> int:
    """计算指标并生成 HTML 报告。

    Args:
        args: argparse 命名空间。

    Returns:
        进程退出码：0 成功；1 没有可用数据。
    """
    settings, indices = _load_config(args)
    selected = _selected_indices(args, indices)
    analyses = _load_analyses(settings, selected)
    if not analyses:
        LOGGER.error("没有可用数据，请先运行 indexval fetch")
        return 1
    conn = db.connect(settings.project.db_path)
    try:
        external_refs = db.load_external_valuation(conn)
    finally:
        conn.close()
    output_dir = Path(args.output_dir).expanduser() if args.output_dir else None
    method = args.method
    paths = build_report(
        analyses,
        settings,
        output_dir=output_dir,
        method=method,
        external_refs=external_refs,
    )
    LOGGER.info("报告已生成：%s", paths["summary"])
    for index_id, path in paths["details"].items():
        LOGGER.info("  详情 %s：%s", index_id, path)
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    """执行 fetch + report。

    Args:
        args: argparse 命名空间。

    Returns:
        进程退出码。
    """
    fetch_args = argparse.Namespace(**vars(args))
    if not hasattr(fetch_args, "no_weights"):
        fetch_args.no_weights = False
    fetch_code = cmd_fetch(fetch_args)
    report_code = cmd_report(args)
    return 0 if fetch_code == 0 and report_code == 0 else 1


def cmd_info(args: argparse.Namespace) -> int:
    """打印配置与本地数据状态。

    Args:
        args: argparse 命名空间。

    Returns:
        进程退出码 0。
    """
    settings, indices = _load_config(args)
    print(f"项目根目录: {settings.project.root}")
    print(f"数据库: {settings.project.db_path}")
    print(f"报告目录: {settings.project.reports_dir}")
    print(f"默认结论方法: {settings.valuation.method}")
    print(f"格雷厄姆参数: base_pe={settings.graham.base_pe}, "
          f"growth_multiplier={settings.graham.growth_multiplier}, "
          f"bond_adjustment={settings.graham.bond_adjustment}, "
          f"Y={settings.graham.bond_yield_field}, "
          f"g=[{settings.graham.growth_min_pct},{settings.graham.growth_max_pct}]%")
    print("指数:")
    for item in indices:
        state = "启用" if item.enabled else "未启用"
        print(f"  - {item.id:12s} {item.name:12s} {item.index_code:8s} "
              f"{item.provider:8s} {state}  场内={item.funds.etf or '—'} 场外={item.funds.otf or '—'}")
    conn = db.connect(settings.project.db_path)
    db.init_schema(conn)
    try:
        available = db.available_daily_indices(conn)
        print(f"本地已有行情数据的指数: {', '.join(available) if available else '无'}")
        rates = db.load_rates(conn)
        if rates.empty:
            print("本地利率数据: 无")
        else:
            print(f"本地利率数据: {len(rates)} 行，"
                  f"{rates['date'].min().date()} ~ {rates['date'].max().date()}")
    finally:
        conn.close()
    return 0


def _add_common_arguments(parser: argparse.ArgumentParser) -> None:
    """为子命令添加通用参数。

    Args:
        parser: argparse 子解析器。

    Returns:
        None
    """
    parser.add_argument("--settings", type=str, default=None, help="settings.yaml 路径")
    parser.add_argument("--indices-file", type=str, default=None, help="indices.yaml 路径")
    parser.add_argument("--verbose", action="store_true", help="输出 DEBUG 日志")


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。

    Returns:
        argparse.ArgumentParser。
    """
    parser = argparse.ArgumentParser(
        prog="indexval",
        description="指数估值、风险与投资价值分析工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    fetch_parser = sub.add_parser("fetch", help="抓取数据并写入本地")
    _add_common_arguments(fetch_parser)
    fetch_parser.add_argument("--indices", type=str, default=None,
                              help="逗号分隔的指数 id，如 csi300,csi500")
    fetch_parser.add_argument("--include-disabled", action="store_true",
                              help="同时抓取 enabled=false 的指数（未实现的数据源会跳过）")
    fetch_parser.add_argument("--no-weights", action="store_true",
                              help="不抓取当前成分权重")
    fetch_parser.set_defaults(func=cmd_fetch)

    report_parser = sub.add_parser("report", help="计算并生成 HTML 报告")
    _add_common_arguments(report_parser)
    report_parser.add_argument("--indices", type=str, default=None,
                               help="逗号分隔的指数 id")
    report_parser.add_argument("--include-disabled", action="store_true",
                               help="同时报告 enabled=false 的指数")
    report_parser.add_argument("--method", type=str, default=None, choices=sorted(ALLOWED_METHODS),
                               help="结论方法；默认使用 settings.yaml 中的 valuation.method")
    report_parser.add_argument("--output-dir", type=str, default=None,
                               help="HTML 输出目录；默认 reports/")
    report_parser.set_defaults(func=cmd_report)

    update_parser = sub.add_parser("update", help="fetch + report")
    _add_common_arguments(update_parser)
    update_parser.add_argument("--indices", type=str, default=None)
    update_parser.add_argument("--include-disabled", action="store_true")
    update_parser.add_argument("--no-weights", action="store_true")
    update_parser.add_argument("--method", type=str, default=None, choices=sorted(ALLOWED_METHODS))
    update_parser.add_argument("--output-dir", type=str, default=None)
    update_parser.set_defaults(func=cmd_update)

    info_parser = sub.add_parser("info", help="打印配置与本地数据状态")
    _add_common_arguments(info_parser)
    info_parser.set_defaults(func=cmd_info)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """命令行主函数。

    Args:
        argv: 参数列表；None 使用 sys.argv。

    Returns:
        进程退出码。
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(bool(getattr(args, "verbose", False)))
    try:
        return int(args.func(args))
    except (ConfigError, ValueError) as exc:
        LOGGER.error("配置或参数错误: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
