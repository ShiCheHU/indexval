"""DuckDB 存储层。

功能：
    保存清洗后的指数日频行情/PE、利率、最新估值与成分权重，并提供读取接口。
    表结构使用主键 + INSERT OR REPLACE 实现幂等更新。

表：
    index_daily            指数日频收盘、PE-TTM、成交量/成交额、样本数量
    rates_daily            中/美 10Y 国债收益率
    index_latest_valuation 最新指数估值（PE1/PE2、股息率1/2）
    index_fundamentals     周频 PE/PB/ROE（蛋卷等补充源）
    index_weights          当前成分权重快照（为后续 PB/股息率自算准备）

用法：
    from indexval.store import db
    conn = db.connect("data/valtool.duckdb")
    db.init_schema(conn)
    db.upsert_index_daily(conn, "csi300", frame, source="csindex")
    daily = db.load_index_daily(conn, "csi300")
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import duckdb
import pandas as pd

DAILY_COLUMNS = [
    "index_id",
    "date",
    "close",
    "pe_ttm",
    "volume",
    "turnover",
    "cons_number",
    "source",
    "fetched_at",
]
RATE_COLUMNS = ["date", "cn_10y", "us_10y", "source", "fetched_at"]
LATEST_COLUMNS = ["index_id", "date", "pe1", "pe2", "dy1", "dy2", "source", "fetched_at"]
FUNDAMENTAL_COLUMNS = [
    "index_id",
    "date",
    "pe_ttm",
    "pb",
    "roe",
    "source",
    "fetched_at",
]
WEIGHT_COLUMNS = [
    "index_id",
    "as_of",
    "stock_code",
    "stock_name",
    "exchange",
    "weight",
    "source",
    "fetched_at",
]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS index_daily (
    index_id VARCHAR NOT NULL,
    date DATE NOT NULL,
    close DOUBLE,
    pe_ttm DOUBLE,
    volume DOUBLE,
    turnover DOUBLE,
    cons_number DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP,
    PRIMARY KEY (index_id, date)
);

CREATE TABLE IF NOT EXISTS rates_daily (
    date DATE PRIMARY KEY,
    cn_10y DOUBLE,
    us_10y DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS index_latest_valuation (
    index_id VARCHAR PRIMARY KEY,
    date DATE,
    pe1 DOUBLE,
    pe2 DOUBLE,
    dy1 DOUBLE,
    dy2 DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS index_weights (
    index_id VARCHAR NOT NULL,
    as_of DATE NOT NULL,
    stock_code VARCHAR NOT NULL,
    stock_name VARCHAR,
    exchange VARCHAR,
    weight DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP,
    PRIMARY KEY (index_id, as_of, stock_code)
);

CREATE TABLE IF NOT EXISTS index_total_return (
    index_id VARCHAR NOT NULL,
    date DATE NOT NULL,
    close DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP,
    PRIMARY KEY (index_id, date)
);

CREATE TABLE IF NOT EXISTS index_fundamentals (
    index_id VARCHAR NOT NULL,
    date DATE NOT NULL,
    pe_ttm DOUBLE,
    pb DOUBLE,
    roe DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP,
    PRIMARY KEY (index_id, date)
);

CREATE TABLE IF NOT EXISTS industry_metrics (
    universe VARCHAR NOT NULL,
    industry VARCHAR NOT NULL,
    n_firms DOUBLE,
    beta DOUBLE,
    cost_of_equity DOUBLE,
    cost_of_capital DOUBLE,
    growth_pct DOUBLE,
    updated_at DATE,
    fetched_at TIMESTAMP,
    PRIMARY KEY (universe, industry)
);

CREATE TABLE IF NOT EXISTS external_valuation (
    source VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    label VARCHAR,
    value DOUBLE,
    as_of DATE,
    fetched_at TIMESTAMP,
    PRIMARY KEY (source, name)
);

CREATE TABLE IF NOT EXISTS stock_sector (
    ticker VARCHAR PRIMARY KEY,
    sector VARCHAR,
    industry VARCHAR,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_industry (
    stock_code VARCHAR PRIMARY KEY,
    industry VARCHAR,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS industry_growth (
    industry_code VARCHAR PRIMARY KEY,
    growth_pct DOUBLE,
    n_years DOUBLE,
    updated_at DATE,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS etf_valuation (
    index_id VARCHAR PRIMARY KEY,
    ticker VARCHAR,
    as_of DATE,
    pe DOUBLE,
    pb DOUBLE,
    dividend_yield_pct DOUBLE,
    sec_yield_pct DOUBLE,
    eps_growth_pct DOUBLE,
    expense_pct DOUBLE,
    roe_pct DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS etf_dividends (
    index_id VARCHAR NOT NULL,
    ex_date DATE NOT NULL,
    amount DOUBLE,
    source VARCHAR,
    fetched_at TIMESTAMP,
    PRIMARY KEY (index_id, ex_date)
);
"""


def connect(db_path: str | Path) -> duckdb.DuckDBPyConnection:
    """连接（或创建）DuckDB 数据库。

    Args:
        db_path: 数据库文件路径；目录不存在时自动创建。

    Returns:
        DuckDB 连接。
    """
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))


def init_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """创建所有表（幂等）。

    Args:
        conn: DuckDB 连接。

    Returns:
        None
    """
    conn.execute(SCHEMA_SQL)
    # 兼容旧数据库：已有表补列（DuckDB 支持 IF NOT EXISTS）
    conn.execute("ALTER TABLE index_daily ADD COLUMN IF NOT EXISTS volume DOUBLE")
    conn.execute("ALTER TABLE index_daily ADD COLUMN IF NOT EXISTS turnover DOUBLE")
    conn.execute("ALTER TABLE index_weights ADD COLUMN IF NOT EXISTS industry VARCHAR")


def _register(conn: duckdb.DuckDBPyConnection, name: str, frame: pd.DataFrame) -> None:
    """把 DataFrame 注册为临时视图。

    Args:
        conn: DuckDB 连接。
        name: 视图名。
        frame: 数据。

    Returns:
        None
    """
    conn.register(name, frame)


def upsert_index_daily(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "csindex",
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新指数日频数据。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id（配置中的 id，如 csi300）。
        frame: 至少包含 date、close 列；可选 pe_ttm、volume、turnover、cons_number。
        source: 数据源名称。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "index_id": str(index_id),
            "date": pd.to_datetime(frame["date"]).dt.date,
            "close": pd.to_numeric(frame.get("close"), errors="coerce"),
            "pe_ttm": pd.to_numeric(frame.get("pe_ttm"), errors="coerce"),
            "volume": pd.to_numeric(frame.get("volume"), errors="coerce"),
            "turnover": pd.to_numeric(frame.get("turnover"), errors="coerce"),
            "cons_number": pd.to_numeric(frame.get("cons_number"), errors="coerce"),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["date"])
    _register(conn, "_index_daily_df", data)
    conn.execute(
        """
        INSERT INTO index_daily AS t
            (index_id, date, close, pe_ttm, volume, turnover, cons_number,
             source, fetched_at)
        SELECT index_id, date, close, pe_ttm, volume, turnover, cons_number,
               source, fetched_at
        FROM _index_daily_df
        ON CONFLICT (index_id, date) DO UPDATE SET
            close = COALESCE(excluded.close, t.close),
            pe_ttm = COALESCE(excluded.pe_ttm, t.pe_ttm),
            volume = COALESCE(excluded.volume, t.volume),
            turnover = COALESCE(excluded.turnover, t.turnover),
            cons_number = COALESCE(excluded.cons_number, t.cons_number),
            source = excluded.source,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def upsert_rates(
    conn: duckdb.DuckDBPyConnection,
    frame: pd.DataFrame,
    source: str = "eastmoney",
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新中美国债收益率。

    Args:
        conn: DuckDB 连接。
        frame: 至少包含 date、cn_10y、us_10y。
        source: 数据源名称。
        fetched_at: 抓取时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "date": pd.to_datetime(frame["date"]).dt.date,
            "cn_10y": pd.to_numeric(frame.get("cn_10y"), errors="coerce"),
            "us_10y": pd.to_numeric(frame.get("us_10y"), errors="coerce"),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["date"])
    _register(conn, "_rates_df", data)
    conn.execute(
        """
        INSERT OR REPLACE INTO rates_daily
        SELECT date, cn_10y, us_10y, source, fetched_at
        FROM _rates_df
        """
    )
    return len(data)


def upsert_latest_valuation(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "csindex",
    fetched_at: datetime | None = None,
) -> int:
    """写入最新指数估值（每个指数保留最新一行）。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        frame: 包含 date、pe1、pe2、dy1、dy2 的 DataFrame。
        source: 数据源名称。
        fetched_at: 抓取时间。

    Returns:
        写入的行数（0 或 1）。
    """
    if frame.empty:
        return 0
    latest = frame.sort_values("date").iloc[-1]
    data = pd.DataFrame(
        [
            {
                "index_id": str(index_id),
                "date": pd.Timestamp(latest["date"]).date(),
                "pe1": pd.to_numeric(pd.Series([latest.get("pe1")]), errors="coerce").iloc[0],
                "pe2": pd.to_numeric(pd.Series([latest.get("pe2")]), errors="coerce").iloc[0],
                "dy1": pd.to_numeric(pd.Series([latest.get("dy1")]), errors="coerce").iloc[0],
                "dy2": pd.to_numeric(pd.Series([latest.get("dy2")]), errors="coerce").iloc[0],
                "source": source,
                "fetched_at": fetched_at or datetime.now(),
            }
        ]
    )
    _register(conn, "_latest_df", data)
    conn.execute(
        """
        INSERT OR REPLACE INTO index_latest_valuation
        SELECT index_id, date, pe1, pe2, dy1, dy2, source, fetched_at
        FROM _latest_df
        """
    )
    return 1


def upsert_weights(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "csindex",
    fetched_at: datetime | None = None,
) -> int:
    """写入当前成分权重快照。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        frame: 包含 date、stock_code、stock_name、exchange、weight。
        source: 数据源名称。
        fetched_at: 抓取时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "index_id": str(index_id),
            "as_of": pd.to_datetime(frame["date"]).dt.date,
            "stock_code": frame["stock_code"].astype(str),
            "stock_name": frame.get("stock_name"),
            "exchange": frame.get("exchange"),
            "weight": pd.to_numeric(frame["weight"], errors="coerce"),
            "industry": (
                frame["industry"].astype(str)
                .replace({"": None, "nan": None, "None": None, "-": None})
                if "industry" in frame.columns
                else None
            ),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["as_of", "stock_code"])
    _register(conn, "_weights_df", data)
    conn.execute(
        """
        INSERT INTO index_weights AS t
            (index_id, as_of, stock_code, stock_name, exchange, weight,
             industry, source, fetched_at)
        SELECT index_id, as_of, stock_code, stock_name, exchange, weight,
               industry, source, fetched_at
        FROM _weights_df
        ON CONFLICT (index_id, as_of, stock_code) DO UPDATE SET
            stock_name = excluded.stock_name,
            exchange = excluded.exchange,
            weight = excluded.weight,
            industry = COALESCE(excluded.industry, t.industry),
            source = excluded.source,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def upsert_index_total_return(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "csindex",
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新指数全收益（Total Return）日频数据。

    全收益指数与价格指数的 12 个月收益差用于推导历史股息率。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        frame: 至少包含 date、close 列。
        source: 数据源名称。
        fetched_at: 抓取时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "index_id": str(index_id),
            "date": pd.to_datetime(frame["date"]).dt.date,
            "close": pd.to_numeric(frame["close"], errors="coerce"),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["date"])
    _register(conn, "_total_return_df", data)
    conn.execute(
        """
        INSERT OR REPLACE INTO index_total_return
        SELECT index_id, date, close, source, fetched_at
        FROM _total_return_df
        """
    )
    return len(data)


def upsert_index_fundamentals(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "danjuan",
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新指数周频 PE/PB/ROE。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        frame: 至少包含 date；可选 pe_ttm、pb、roe。
        source: 数据源名称。
        fetched_at: 抓取时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "index_id": str(index_id),
            "date": pd.to_datetime(frame["date"]).dt.date,
            "pe_ttm": pd.to_numeric(frame.get("pe_ttm"), errors="coerce"),
            "pb": pd.to_numeric(frame.get("pb"), errors="coerce"),
            "roe": pd.to_numeric(frame.get("roe"), errors="coerce"),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["date"])
    _register(conn, "_fundamentals_df", data)
    conn.execute(
        """
        INSERT OR REPLACE INTO index_fundamentals
        SELECT index_id, date, pe_ttm, pb, roe, source, fetched_at
        FROM _fundamentals_df
        """
    )
    return len(data)


def load_index_fundamentals(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """读取指数周频 PE/PB/ROE。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        start: 可选开始日期。
        end: 可选结束日期。

    Returns:
        DataFrame，列：date、pe_ttm、pb、roe。
    """
    sql = (
        "SELECT date, pe_ttm, pb, roe FROM index_fundamentals "
        "WHERE index_id = ?"
    )
    params: list[Any] = [str(index_id)]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    sql += " ORDER BY date"
    frame = conn.execute(sql, params).df()
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"])
    return frame


def load_weights(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
) -> pd.DataFrame:
    """读取某个指数最新时点的成分权重。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。

    Returns:
        DataFrame，列：stock_code、stock_name、exchange、weight、as_of、source；
        没有数据时返回空表。
    """
    frame = conn.execute(
        """
        SELECT stock_code, stock_name, exchange, weight, industry, as_of, source
        FROM index_weights
        WHERE index_id = ?
          AND as_of = (
              SELECT max(as_of) FROM index_weights WHERE index_id = ?
          )
        ORDER BY weight DESC NULLS LAST
        """,
        [str(index_id), str(index_id)],
    ).df()
    if not frame.empty:
        frame["as_of"] = pd.to_datetime(frame["as_of"])
    return frame


def load_index_total_return(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """读取指数全收益日频数据。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        start: 可选开始日期（YYYY-MM-DD）。
        end: 可选结束日期。

    Returns:
        DataFrame，列：date、close。
    """
    sql = "SELECT date, close FROM index_total_return WHERE index_id = ?"
    params: list[Any] = [str(index_id)]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    sql += " ORDER BY date"
    frame = conn.execute(sql, params).df()
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"])
    return frame


def load_index_daily(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """读取指数日频数据。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。
        start: 可选开始日期（YYYY-MM-DD）。
        end: 可选结束日期。

    Returns:
        DataFrame，列：date、close、pe_ttm、volume、turnover、cons_number。
    """
    sql = (
        "SELECT date, close, pe_ttm, volume, turnover, cons_number "
        "FROM index_daily WHERE index_id = ?"
    )
    params: list[Any] = [str(index_id)]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    sql += " ORDER BY date"
    frame = conn.execute(sql, params).df()
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"])
    return frame


def load_rates(
    conn: duckdb.DuckDBPyConnection,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """读取中美国债收益率。

    Args:
        conn: DuckDB 连接。
        start: 可选开始日期。
        end: 可选结束日期。

    Returns:
        DataFrame，列：date、cn_10y、us_10y。
    """
    sql = "SELECT date, cn_10y, us_10y FROM rates_daily WHERE 1 = 1"
    params: list[Any] = []
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    sql += " ORDER BY date"
    frame = conn.execute(sql, params).df()
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"])
    return frame


def load_latest_valuation(conn: duckdb.DuckDBPyConnection, index_id: str) -> dict[str, Any] | None:
    """读取某个指数的最新官方估值。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。

    Returns:
        包含 date/pe1/pe2/dy1/dy2 的字典；不存在时返回 None。
    """
    frame = conn.execute(
        "SELECT date, pe1, pe2, dy1, dy2 FROM index_latest_valuation WHERE index_id = ?",
        [str(index_id)],
    ).df()
    if frame.empty:
        return None
    row = frame.iloc[0]
    return {
        "date": pd.Timestamp(row["date"]),
        "pe1": float(row["pe1"]) if pd.notna(row["pe1"]) else None,
        "pe2": float(row["pe2"]) if pd.notna(row["pe2"]) else None,
        "dy1": float(row["dy1"]) if pd.notna(row["dy1"]) else None,
        "dy2": float(row["dy2"]) if pd.notna(row["dy2"]) else None,
    }


def available_daily_indices(conn: duckdb.DuckDBPyConnection) -> list[str]:
    """列出已有日频数据的指数 id。

    Args:
        conn: DuckDB 连接。

    Returns:
        指数 id 列表。
    """
    frame = conn.execute(
        "SELECT DISTINCT index_id FROM index_daily ORDER BY index_id"
    ).df()
    return frame["index_id"].astype(str).tolist()


def upsert_industry_metrics(
    conn: duckdb.DuckDBPyConnection,
    frame: pd.DataFrame,
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新 Damodaran 行业指标（股权成本、增速等）。

    Args:
        conn: DuckDB 连接。
        frame: 至少包含 universe、industry 列；可选 n_firms、beta、
            cost_of_equity、cost_of_capital、growth_pct、updated_at。
            数值以百分数存储（如 9.35 表示 9.35%）。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "universe": frame["universe"].astype(str),
            "industry": frame["industry"].astype(str),
            "n_firms": pd.to_numeric(frame.get("n_firms"), errors="coerce"),
            "beta": pd.to_numeric(frame.get("beta"), errors="coerce"),
            "cost_of_equity": pd.to_numeric(frame.get("cost_of_equity"), errors="coerce"),
            "cost_of_capital": pd.to_numeric(frame.get("cost_of_capital"), errors="coerce"),
            "growth_pct": pd.to_numeric(frame.get("growth_pct"), errors="coerce"),
            "updated_at": pd.to_datetime(frame.get("updated_at"), errors="coerce").dt.date,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["universe", "industry"])
    _register(conn, "_industry_metrics_df", data)
    conn.execute(
        """
        INSERT INTO industry_metrics AS t
            (universe, industry, n_firms, beta, cost_of_equity,
             cost_of_capital, growth_pct, updated_at, fetched_at)
        SELECT universe, industry, n_firms, beta, cost_of_equity,
               cost_of_capital, growth_pct, updated_at, fetched_at
        FROM _industry_metrics_df
        ON CONFLICT (universe, industry) DO UPDATE SET
            n_firms = COALESCE(excluded.n_firms, t.n_firms),
            beta = COALESCE(excluded.beta, t.beta),
            cost_of_equity = COALESCE(excluded.cost_of_equity, t.cost_of_equity),
            cost_of_capital = COALESCE(excluded.cost_of_capital, t.cost_of_capital),
            growth_pct = COALESCE(excluded.growth_pct, t.growth_pct),
            updated_at = COALESCE(excluded.updated_at, t.updated_at),
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_industry_metrics(
    conn: duckdb.DuckDBPyConnection,
    universe: str | None = None,
) -> pd.DataFrame:
    """读取 Damodaran 行业指标。

    Args:
        conn: DuckDB 连接。
        universe: 可选过滤（us | emerging）；None 返回全部。

    Returns:
        DataFrame，列：universe、industry、n_firms、beta、cost_of_equity、
        cost_of_capital、growth_pct、updated_at。
    """
    sql = (
        "SELECT universe, industry, n_firms, beta, cost_of_equity, "
        "cost_of_capital, growth_pct, updated_at FROM industry_metrics"
    )
    params: list[Any] = []
    if universe:
        sql += " WHERE universe = ?"
        params.append(str(universe))
    sql += " ORDER BY universe, industry"
    frame = conn.execute(sql, params).df()
    if not frame.empty:
        frame["updated_at"] = pd.to_datetime(frame["updated_at"], errors="coerce")
    return frame


def upsert_external_valuation(
    conn: duckdb.DuckDBPyConnection,
    rows: Sequence[Mapping[str, Any]],
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新外部估值参考（如 FactSet 周报的 forward P/E）。

    Args:
        conn: DuckDB 连接。
        rows: 字典列表，每项包含 source、name、value，可选 label、as_of。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if not rows:
        return 0
    data = pd.DataFrame(
        [
            {
                "source": str(row["source"]),
                "name": str(row["name"]),
                "label": str(row.get("label") or row["name"]),
                "value": pd.to_numeric(row.get("value"), errors="coerce"),
                "as_of": pd.to_datetime(row.get("as_of"), errors="coerce").date(),
                "fetched_at": fetched_at or datetime.now(),
            }
            for row in rows
        ]
    ).dropna(subset=["source", "name", "value"])
    if data.empty:
        return 0
    _register(conn, "_external_valuation_df", data)
    conn.execute(
        """
        INSERT INTO external_valuation AS t
            (source, name, label, value, as_of, fetched_at)
        SELECT source, name, label, value, as_of, fetched_at
        FROM _external_valuation_df
        ON CONFLICT (source, name) DO UPDATE SET
            label = excluded.label,
            value = excluded.value,
            as_of = COALESCE(excluded.as_of, t.as_of),
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_external_valuation(
    conn: duckdb.DuckDBPyConnection,
    source: str | None = None,
) -> dict[str, dict[str, Any]]:
    """读取外部估值参考。

    Args:
        conn: DuckDB 连接。
        source: 可选过滤（如 factset）；None 返回全部。

    Returns:
        以 name 为键的字典，值为 {label, value, as_of, source, fetched_at}。
    """
    sql = (
        "SELECT source, name, label, value, as_of, fetched_at "
        "FROM external_valuation"
    )
    params: list[Any] = []
    if source:
        sql += " WHERE source = ?"
        params.append(str(source))
    result: dict[str, dict[str, Any]] = {}
    for row in conn.execute(sql, params).fetchall():
        result[str(row[1])] = {
            "source": str(row[0]),
            "name": str(row[1]),
            "label": str(row[2]),
            "value": row[3],
            "as_of": pd.Timestamp(row[4]).date() if row[4] is not None else None,
            "fetched_at": row[5],
        }
    return result


def upsert_stock_sectors(
    conn: duckdb.DuckDBPyConnection,
    frame: pd.DataFrame,
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新个股行业（Nasdaq summary 的 Sector/Industry 字段）。

    Args:
        conn: DuckDB 连接。
        frame: 列：ticker、sector、industry。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "ticker": frame["ticker"].astype(str).str.upper(),
            "sector": frame["sector"].astype(str),
            "industry": frame["industry"].astype(str),
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["ticker"])
    data = data.drop_duplicates(subset=["ticker"], keep="last")
    _register(conn, "_stock_sector_df", data)
    conn.execute(
        """
        INSERT INTO stock_sector AS t (ticker, sector, industry, fetched_at)
        SELECT ticker, sector, industry, fetched_at FROM _stock_sector_df
        ON CONFLICT (ticker) DO UPDATE SET
            sector = excluded.sector,
            industry = excluded.industry,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_stock_sectors(
    conn: duckdb.DuckDBPyConnection,
    tickers: Sequence[str],
) -> pd.DataFrame:
    """读取已缓存的个股行业。

    Args:
        conn: DuckDB 连接。
        tickers: 股票代码列表。

    Returns:
        DataFrame，列：ticker、sector、industry。
    """
    if not tickers:
        return pd.DataFrame(columns=["ticker", "sector", "industry"])
    placeholders = ",".join("?" for _ in tickers)
    frame = conn.execute(
        f"SELECT ticker, sector, industry FROM stock_sector "
        f"WHERE ticker IN ({placeholders})",
        [str(t).upper() for t in tickers],
    ).df()
    return frame


def upsert_stock_industries(
    conn: duckdb.DuckDBPyConnection,
    frame: pd.DataFrame,
    fetched_at: datetime | None = None,
) -> int:
    """写入/缓存 A 股个股行业（东方财富 f100 字段）。

    Args:
        conn: DuckDB 连接。
        frame: 列：stock_code、industry。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "stock_code": frame["stock_code"].astype(str),
            "industry": frame["industry"].astype(str),
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["stock_code", "industry"])
    if data.empty:
        return 0
    data = data.drop_duplicates(subset=["stock_code"], keep="last")
    _register(conn, "_stock_industry_df", data)
    conn.execute(
        """
        INSERT INTO stock_industry AS t (stock_code, industry, fetched_at)
        SELECT stock_code, industry, fetched_at FROM _stock_industry_df
        ON CONFLICT (stock_code) DO UPDATE SET
            industry = excluded.industry,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_stock_industries(
    conn: duckdb.DuckDBPyConnection,
    stock_codes: Sequence[str],
) -> pd.DataFrame:
    """读取已缓存的 A 股个股行业。

    Args:
        conn: DuckDB 连接。
        stock_codes: 股票代码列表。

    Returns:
        DataFrame，列：stock_code、industry。
    """
    if not stock_codes:
        return pd.DataFrame(columns=["stock_code", "industry"])
    placeholders = ",".join("?" for _ in stock_codes)
    frame = conn.execute(
        f"SELECT stock_code, industry FROM stock_industry "
        f"WHERE stock_code IN ({placeholders})",
        [str(code) for code in stock_codes],
    ).df()
    return frame


def upsert_industry_growth(
    conn: duckdb.DuckDBPyConnection,
    frame: pd.DataFrame,
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新中证一级行业指数的历史盈利增速。

    Args:
        conn: DuckDB 连接。
        frame: 列：industry_code、growth_pct、n_years、updated_at。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "industry_code": frame["industry_code"].astype(str),
            "growth_pct": pd.to_numeric(frame.get("growth_pct"), errors="coerce"),
            "n_years": pd.to_numeric(frame.get("n_years"), errors="coerce"),
            "updated_at": pd.to_datetime(frame.get("updated_at"), errors="coerce").dt.date,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["industry_code"])
    _register(conn, "_industry_growth_df", data)
    conn.execute(
        """
        INSERT INTO industry_growth AS t
            (industry_code, growth_pct, n_years, updated_at, fetched_at)
        SELECT industry_code, growth_pct, n_years, updated_at, fetched_at
        FROM _industry_growth_df
        ON CONFLICT (industry_code) DO UPDATE SET
            growth_pct = excluded.growth_pct,
            n_years = excluded.n_years,
            updated_at = excluded.updated_at,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_industry_growth(
    conn: duckdb.DuckDBPyConnection,
) -> pd.DataFrame:
    """读取中证一级行业指数增速。

    Args:
        conn: DuckDB 连接。

    Returns:
        DataFrame，列：industry_code、growth_pct、n_years、updated_at。
    """
    frame = conn.execute(
        "SELECT industry_code, growth_pct, n_years, updated_at "
        "FROM industry_growth ORDER BY industry_code"
    ).df()
    return frame


def upsert_etf_valuation(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    snapshot: Mapping[str, Any],
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新美股 ETF 估值快照（发行商当前值，无历史）。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id（如 spyd）。
        snapshot: 快照字典，见 adapters.etf.fetch_etf_snapshot。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数（0 或 1）。
    """
    if not snapshot:
        return 0
    row = pd.DataFrame(
        [
            {
                "index_id": str(index_id),
                "ticker": str(snapshot.get("ticker") or index_id).upper(),
                "as_of": pd.to_datetime(snapshot.get("as_of"), errors="coerce").date()
                if snapshot.get("as_of") is not None
                else None,
                "pe": pd.to_numeric(snapshot.get("pe"), errors="coerce"),
                "pb": pd.to_numeric(snapshot.get("pb"), errors="coerce"),
                "dividend_yield_pct": pd.to_numeric(
                    snapshot.get("dividend_yield_pct"), errors="coerce"
                ),
                "sec_yield_pct": pd.to_numeric(
                    snapshot.get("sec_yield_pct"), errors="coerce"
                ),
                "eps_growth_pct": pd.to_numeric(
                    snapshot.get("eps_growth_pct"), errors="coerce"
                ),
                "expense_pct": pd.to_numeric(
                    snapshot.get("expense_pct"), errors="coerce"
                ),
                "roe_pct": pd.to_numeric(snapshot.get("roe_pct"), errors="coerce"),
                "source": str(snapshot.get("source") or ""),
                "fetched_at": fetched_at or datetime.now(),
            }
        ]
    )
    _register(conn, "_etf_valuation_df", row)
    conn.execute(
        """
        INSERT INTO etf_valuation AS t
            (index_id, ticker, as_of, pe, pb, dividend_yield_pct, sec_yield_pct,
             eps_growth_pct, expense_pct, roe_pct, source, fetched_at)
        SELECT index_id, ticker, as_of, pe, pb, dividend_yield_pct, sec_yield_pct,
               eps_growth_pct, expense_pct, roe_pct, source, fetched_at
        FROM _etf_valuation_df
        ON CONFLICT (index_id) DO UPDATE SET
            ticker = excluded.ticker,
            as_of = COALESCE(excluded.as_of, t.as_of),
            pe = COALESCE(excluded.pe, t.pe),
            pb = COALESCE(excluded.pb, t.pb),
            dividend_yield_pct = COALESCE(excluded.dividend_yield_pct, t.dividend_yield_pct),
            sec_yield_pct = COALESCE(excluded.sec_yield_pct, t.sec_yield_pct),
            eps_growth_pct = COALESCE(excluded.eps_growth_pct, t.eps_growth_pct),
            expense_pct = COALESCE(excluded.expense_pct, t.expense_pct),
            roe_pct = COALESCE(excluded.roe_pct, t.roe_pct),
            source = excluded.source,
            fetched_at = excluded.fetched_at
        """
    )
    return len(row)


def load_etf_valuation(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
) -> dict[str, Any] | None:
    """读取美股 ETF 估值快照。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id（如 spyd）。

    Returns:
        快照字典（ticker、as_of、pe、pb、dividend_yield_pct、sec_yield_pct、
        eps_growth_pct、expense_pct、roe_pct、source）；不存在时返回 None。
    """
    frame = conn.execute(
        "SELECT ticker, as_of, pe, pb, dividend_yield_pct, sec_yield_pct, "
        "eps_growth_pct, expense_pct, roe_pct, source, fetched_at "
        "FROM etf_valuation WHERE index_id = ?",
        [str(index_id)],
    ).df()
    if frame.empty:
        return None
    row = frame.iloc[0]

    def _value(key: str) -> Any:
        value = row.get(key)
        if pd.isna(value):
            return None
        return value

    as_of = _value("as_of")
    return {
        "ticker": _value("ticker"),
        "as_of": pd.Timestamp(as_of).date() if as_of is not None else None,
        "pe": _value("pe"),
        "pb": _value("pb"),
        "dividend_yield_pct": _value("dividend_yield_pct"),
        "sec_yield_pct": _value("sec_yield_pct"),
        "eps_growth_pct": _value("eps_growth_pct"),
        "expense_pct": _value("expense_pct"),
        "roe_pct": _value("roe_pct"),
        "source": _value("source"),
        "fetched_at": _value("fetched_at"),
    }


def upsert_etf_dividends(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
    frame: pd.DataFrame,
    source: str = "wisesheets",
    fetched_at: datetime | None = None,
) -> int:
    """写入/更新美股 ETF 的拆分调整后分红历史。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id（如 schd）。
        frame: 列：date（除息日）、dividend（拆分调整后金额）。
        source: 数据源名称。
        fetched_at: 抓取时间；默认当前时间。

    Returns:
        写入的行数。
    """
    if frame is None or frame.empty:
        return 0
    data = pd.DataFrame(
        {
            "index_id": str(index_id),
            "ex_date": pd.to_datetime(frame["date"]).dt.date,
            "amount": pd.to_numeric(frame["dividend"], errors="coerce"),
            "source": source,
            "fetched_at": fetched_at or datetime.now(),
        }
    ).dropna(subset=["ex_date", "amount"])
    if data.empty:
        return 0
    data = data.drop_duplicates(subset=["ex_date"], keep="last")
    _register(conn, "_etf_dividends_df", data)
    conn.execute(
        """
        INSERT INTO etf_dividends AS t (index_id, ex_date, amount, source, fetched_at)
        SELECT index_id, ex_date, amount, source, fetched_at
        FROM _etf_dividends_df
        ON CONFLICT (index_id, ex_date) DO UPDATE SET
            amount = excluded.amount,
            source = excluded.source,
            fetched_at = excluded.fetched_at
        """
    )
    return len(data)


def load_etf_dividends(
    conn: duckdb.DuckDBPyConnection,
    index_id: str,
) -> pd.DataFrame:
    """读取美股 ETF 的分红历史。

    Args:
        conn: DuckDB 连接。
        index_id: 指数 id。

    Returns:
        DataFrame，列：date、amount（按日期升序）；无数据时返回空表。
    """
    frame = conn.execute(
        "SELECT ex_date AS date, amount FROM etf_dividends "
        "WHERE index_id = ? ORDER BY ex_date",
        [str(index_id)],
    ).df()
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"])
    return frame
