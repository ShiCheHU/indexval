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
from typing import Any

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
        INSERT OR REPLACE INTO index_weights
            (index_id, as_of, stock_code, stock_name, exchange, weight,
             industry, source, fetched_at)
        SELECT index_id, as_of, stock_code, stock_name, exchange, weight,
               industry, source, fetched_at
        FROM _weights_df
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
