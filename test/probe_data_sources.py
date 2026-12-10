"""数据源可用性探测脚本（Phase 0 初步验证）。

功能：
    逐一访问项目依赖的公开数据源，检查连通性、字段与历史覆盖，输出 PASS/WARN/FAIL。
    不修改本地数据库，不写入 data 目录；只做只读探测。

用法：
    cd Money
    python test/probe_data_sources.py

说明：
    - CSIndex、东方财富、蛋卷、国证、Nasdaq、HSI 为当前主链路，失败视为 FAIL。
    - FRED、Shiller、Invesco QQQ、Nasdaq NDX 权重导出为备用/后续源，失败只标记 WARN。
    - 运行时间约 1–3 分钟，取决于网络。
"""

from __future__ import annotations

import io
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from indexval.adapters.base import HttpClient  # noqa: E402
from indexval.adapters.cni import fetch_cni_index_history  # noqa: E402
from indexval.adapters.damodaran import (  # noqa: E402
    fetch_damodaran_metrics,
    fetch_nasdaq_stock_sector,
)
from indexval.adapters.factset import fetch_latest_earnings_insight  # noqa: E402
from indexval.adapters.csindex import (  # noqa: E402
    fetch_index_perf,
    fetch_indicator,
    fetch_weights,
)
from indexval.adapters.danjuan import fetch_danjuan_valuation  # noqa: E402
from indexval.adapters.hsi import fetch_hsi_index_history  # noqa: E402
from indexval.adapters.nasdaq import fetch_nasdaq_history  # noqa: E402
from indexval.adapters.qqq import fetch_qqq_holdings  # noqa: E402
from indexval.adapters.rates import fetch_eastmoney_yields  # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


def record(name: str, status: str, detail: str) -> None:
    """记录一条探测结果并打印。

    Args:
        name: 检查项名称。
        status: PASS/WARN/FAIL。
        detail: 详情。

    Returns:
        None
    """
    RESULTS.append((name, status, detail))
    print(f"[{status:4s}] {name}: {detail}")


def run_check(name: str, func: Callable[[], str], required: bool = True) -> None:
    """执行一个检查函数。

    Args:
        name: 检查项名称。
        func: 返回详情字符串的函数，异常表示失败。
        required: 失败时是否标记为 FAIL（False 则 WARN）。

    Returns:
        None
    """
    start = time.time()
    try:
        detail = func()
        elapsed = time.time() - start
        record(name, "PASS", f"{detail}（{elapsed:.1f}s）")
    except Exception as exc:  # noqa: BLE001 - 探测脚本需要捕获所有异常
        elapsed = time.time() - start
        status = "FAIL" if required else "WARN"
        record(name, status, f"{type(exc).__name__}: {exc}（{elapsed:.1f}s）")


def check_csindex_perf() -> str:
    """检查中证 index-perf 历史行情/PE。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    frame, _ = fetch_index_perf(client, "000300", "2011-01-01", date.today())
    if len(frame) < 1000:
        raise RuntimeError(f"沪深300 历史行数偏少: {len(frame)}")
    valid = frame.dropna(subset=["pe_ttm"])
    if valid.empty:
        raise RuntimeError("沪深300 没有非空 PE")
    first = valid["date"].min().date()
    last = frame["date"].max().date()
    return f"沪深300 {len(frame)} 行，PE 起点 {first}，最新 {last}"


def check_csindex_indicator() -> str:
    """检查中证最新估值 Excel（PE/股息率）。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    frame, _ = fetch_indicator(client, "000300")
    if frame.empty:
        raise RuntimeError("indicator 为空")
    latest = frame.iloc[-1]
    return f"{len(frame)} 行，最新 {latest['date'].date()} PE1={latest['pe1']:.2f} 股息率1={latest['dy1']:.2f}%"


def check_csindex_weights() -> str:
    """检查中证当前成分权重。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    frame, _ = fetch_weights(client, "000300")
    if frame.empty:
        raise RuntimeError("权重为空")
    return f"沪深300 权重 {len(frame)} 行，权重合计 {frame['weight'].sum():.2f}%"


def check_target_indices() -> str:
    """检查 A 股目标指数的 PE 历史起点。"""
    codes = {
        "000300": "沪深300",
        "930050": "中证A50",
        "000905": "中证500",
        "000688": "科创50",
        "930740": "沪深300红利低波",
        "H30269": "中证红利低波",
        "000906": "中证800",
        "931069": "中金优选300",
    }
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    parts = []
    for code, name in codes.items():
        frame, _ = fetch_index_perf(client, code, "2000-01-01", date.today())
        valid = frame.dropna(subset=["pe_ttm"])
        if valid.empty:
            parts.append(f"{name}=无PE")
            continue
        parts.append(f"{name}={valid['date'].min().date()}（{len(valid)}行）")
        time.sleep(1.0)
    return "；".join(parts)


def check_rates() -> str:
    """检查东方财富中美国债收益率。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    start = date.today() - timedelta(days=90)
    frame, _ = fetch_eastmoney_yields(client, start_date=start, end_date=date.today())
    if frame.empty:
        raise RuntimeError("利率数据为空")
    latest = frame.iloc[-1]
    return f"{len(frame)} 行，最新 {latest['date'].date()} CN10Y={latest['cn_10y']} US10Y={latest['us_10y']}"


def check_danjuan() -> str:
    """检查蛋卷当前估值与 PE/PB/ROE 历史。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    parts = []
    for code in ("SH000300", "SZ399006", "SP500", "NDX", "HKHSTECH"):
        detail, history, _ = fetch_danjuan_valuation(client, code)
        parts.append(f"{code} PE={detail['pe']:.2f} 历史{len(history)}行")
    return "；".join(parts)


def check_cni() -> str:
    """检查国证指数创业板/创业板R 行情。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    start = date.today() - timedelta(days=365)
    parts = []
    for code, name in (("399006", "创业板指"), ("399606", "创业板R")):
        frame, _ = fetch_cni_index_history(client, code, start, date.today())
        if frame.empty:
            raise RuntimeError(f"{name} 行情为空")
        parts.append(f"{name} {len(frame)} 行，最新 {frame['date'].max().date()}")
    return "；".join(parts)


def check_nasdaq_history() -> str:
    """检查 Nasdaq NDX 与 SPY 日频行情。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    start = date.today() - timedelta(days=365)
    ndx, _ = fetch_nasdaq_history(client, "NDX", start, date.today(), asset_class="index")
    spy, _ = fetch_nasdaq_history(client, "SPY", start, date.today(), asset_class="etf")
    if ndx.empty or spy.empty:
        raise RuntimeError("Nasdaq 行情为空")
    return (
        f"NDX {len(ndx)} 行；SPY {len(spy)} 行；"
        f"最新 {ndx['date'].max().date()}"
    )


def check_hsi_history() -> str:
    """检查恒生科技 HSI 历史点位。"""
    client = HttpClient(timeout_seconds=60, retries=2, rate_limit_seconds=1.0)
    start = date.today() - timedelta(days=365)
    frame, _ = fetch_hsi_index_history(client, "02083.00", start, date.today())
    if frame.empty:
        raise RuntimeError("HSI 行情为空")
    return f"HSTECH {len(frame)} 行，最新 {frame['date'].max().date()}"


def check_fred() -> str:
    """检查 FRED DGS10 CSV。"""
    response = requests.get(
        "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10",
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    response.raise_for_status()
    lines = response.text.strip().splitlines()
    if len(lines) < 10:
        raise RuntimeError(f"FRED 返回行数偏少: {len(lines)}")
    return f"{len(lines) - 1} 行，首行 {lines[1]}"


def check_shiller() -> str:
    """检查 Shiller 月度数据连通性（Phase 3，失败仅 WARN）。

    只读取响应头并立即关闭，避免完整下载 1.6MB 文件导致探测脚本长时间等待。
    """
    response = requests.get(
        "http://www.econ.yale.edu/~shiller/data/ie_data.xls",
        timeout=20,
        stream=True,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    try:
        response.raise_for_status()
        length = response.headers.get("Content-Length")
        if length and int(length) < 100_000:
            raise RuntimeError(f"Shiller 文件偏小: {length} bytes")
        return f"HTTP {response.status_code}，Content-Length={length or '未知'}"
    finally:
        response.close()


def check_qqq() -> str:
    """检查 Invesco QQQ 持仓下载（Phase 3，失败仅 WARN）。

    Invesco 的 dng-api 对普通 HTTP 客户端返回 406，但本机 Chrome headless
    可以打开；适配器会自动回退到 Chrome。返回完整 106 只左右持仓。
    """
    frame, _ = fetch_qqq_holdings(timeout_seconds=20, prefer_http=True)
    if len(frame) < 90:
        raise RuntimeError(f"持仓数量偏少: {len(frame)}")
    latest = frame["date"].max()
    top = frame.sort_values("weight_pct", ascending=False).iloc[0]
    return f"{len(frame)} 只持仓，日期 {latest}，最大权重 {top['ticker']} {top['weight_pct']:.2f}%"


def check_nasdaq_ndx() -> str:
    """检查 Nasdaq 官方 NDX 权重导出（Phase 3 的替代方案）。

    导出包含成分、权重、收盘价、市值、自由流通因子与行业代码。
    """
    trade_date = (date.today() - timedelta(days=1)).isoformat()
    url = (
        "https://indexes.nasdaqomx.com/Index/ExportWeightings/NDX"
        f"?tradeDate={trade_date}T00:00:00&timeOfDay=DPRO"
    )
    response = requests.get(
        url,
        timeout=45,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://indexes.nasdaqomx.com/Index/Weighting/NDX",
        },
    )
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}")
    raw = pd.read_excel(io.BytesIO(response.content), header=None)
    header_rows = raw.index[
        raw.iloc[:, 0].astype(str).str.strip().str.lower() == "symbol"
    ]
    if len(header_rows) == 0:
        raise RuntimeError("导出中找不到 Symbol 表头")
    header = raw.iloc[header_rows[0]].tolist()
    data = raw.iloc[header_rows[0] + 1 :].copy()
    data.columns = header
    data = data.dropna(subset=["Symbol"])
    weights = pd.to_numeric(data.get("Index Weight"), errors="coerce")
    if len(data) < 90:
        raise RuntimeError(f"成分数量偏少: {len(data)}")
    return f"{len(data)} 只成分，权重合计 {weights.sum():.2f}%，日期 {trade_date}"


def check_hsi() -> str:
    """检查恒生指数公司页面（Phase 3，失败仅 WARN）。"""
    response = requests.get(
        "https://www.hsi.com.hk/eng/indexes/all-indexes/hstech",
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    response.raise_for_status()
    if len(response.text) < 1000:
        raise RuntimeError(f"页面过短: {len(response.text)}")
    return f"HTTP 200，{len(response.text)} 字符"


def check_damodaran() -> str:
    """检查 Damodaran 行业数据（行业等效合理 PE 的输入）。"""
    client = HttpClient(timeout_seconds=30, retries=2, rate_limit_seconds=0.5)
    frame, files = fetch_damodaran_metrics(client)
    if frame.empty or "cost_of_equity" not in frame.columns:
        raise RuntimeError("Damodaran 指标为空")
    universes = sorted(set(frame["universe"]))
    updated = frame["updated_at"].max().date()
    return (
        f"{len(frame)} 行（{'/'.join(universes)}），更新于 {updated}，"
        f"文件 {len(files)} 个"
    )


def check_factset() -> str:
    """检查 FactSet Earnings Insight 周报（标普500 外部对照）。"""
    client = HttpClient(timeout_seconds=30, retries=2, rate_limit_seconds=0.5)
    result, _, url = fetch_latest_earnings_insight(client)
    forward = result.get("forward_pe")
    trailing = result.get("trailing_pe")
    if forward is None or trailing is None:
        raise RuntimeError(f"解析不完整: {result}")
    return f"{result['report_date']} forward={forward} trailing={trailing}（{url.rsplit('/', 1)[-1]}）"


def check_nasdaq_stock_sector() -> str:
    """检查 Nasdaq 个股 summary 行业字段（美股持仓行业占比）。"""
    client = HttpClient(timeout_seconds=30, retries=2, rate_limit_seconds=0.5)
    info = fetch_nasdaq_stock_sector(client, "AAPL")
    if not info.get("sector") or not info.get("industry"):
        raise RuntimeError(f"行业字段缺失: {info}")
    return f"AAPL → {info['sector']} / {info['industry']}"


def main() -> int:
    """运行全部探测并汇总。

    Returns:
        进程退出码：有 FAIL 时为 1，否则 0。
    """
    print("=" * 78)
    print("indexval 数据源可用性探测（只读，不写本地数据）")
    print("=" * 78)
    run_check("CSIndex 历史行情/PE", check_csindex_perf)
    run_check("CSIndex 最新估值 Excel", check_csindex_indicator)
    run_check("CSIndex 当前成分权重", check_csindex_weights)
    run_check("A股目标指数 PE 覆盖", check_target_indices)
    run_check("东方财富 中美国债收益率", check_rates)
    run_check("蛋卷 PE/PB/ROE 历史", check_danjuan)
    run_check("国证创业板行情", check_cni)
    run_check("Nasdaq NDX/SPY 行情", check_nasdaq_history)
    run_check("恒生科技 HSI 历史点位", check_hsi_history)
    run_check("FRED DGS10（美股利率备用）", check_fred, required=False)
    run_check("Shiller 月度数据（Phase 3）", check_shiller, required=False)
    run_check("Invesco QQQ 持仓下载（Phase 3）", check_qqq, required=False)
    run_check("Nasdaq 官方 NDX 权重（Phase 3）", check_nasdaq_ndx, required=False)
    run_check("恒生指数公司页面（Phase 3）", check_hsi, required=False)
    run_check("Damodaran 行业数据", check_damodaran, required=False)
    run_check("FactSet Earnings Insight 周报", check_factset, required=False)
    run_check("Nasdaq 个股行业（ICB）", check_nasdaq_stock_sector, required=False)

    print("-" * 78)
    failures = sum(1 for _, status, _ in RESULTS if status == "FAIL")
    warnings = sum(1 for _, status, _ in RESULTS if status == "WARN")
    passes = sum(1 for _, status, _ in RESULTS if status == "PASS")
    print(f"汇总：PASS={passes} WARN={warnings} FAIL={failures}")
    if failures:
        print("存在必需数据源失败，请检查网络或接口变更。")
        return 1
    print("必需数据源均可用。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
