"""存储层与基本面合并测试。"""

from __future__ import annotations

import pandas as pd
import pytest

from indexval.cli import _merge_fundamentals
from indexval.store import db


def test_fundamentals_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "date": [pd.Timestamp("2026-11-01"), pd.Timestamp("2026-12-01")],
            "pe_ttm": [13.0, 13.5],
            "pb": [1.3, 1.4],
            "roe": [9.5, 10.0],
        }
    )
    assert db.upsert_index_fundamentals(conn, "csi300", frame) == 2
    loaded = db.load_index_fundamentals(conn, "csi300")
    assert loaded["pe_ttm"].tolist() == pytest.approx([13.0, 13.5])
    assert loaded["pb"].tolist() == pytest.approx([1.3, 1.4])
    assert loaded["roe"].tolist() == pytest.approx([9.5, 10.0])
    # 同日期重复写入应覆盖，而不是新增
    db.upsert_index_fundamentals(conn, "csi300", frame.tail(1).assign(pb=[1.45]))
    loaded = db.load_index_fundamentals(conn, "csi300")
    assert len(loaded) == 2
    assert loaded["pb"].iloc[-1] == pytest.approx(1.45)
    conn.close()


def test_merge_fundamentals_keeps_official_pe() -> None:
    daily = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-11-02", "2026-12-01"]),
            "close": [4000.0, 4050.0],
            "pe_ttm": [12.0, None],
            "cons_number": [300, 300],
        }
    )
    fundamentals = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-11-01", "2026-12-01"]),
            "pe_ttm": [13.0, 13.5],
            "pb": [1.3, 1.4],
            "roe": [9.5, 10.0],
        }
    )
    merged = _merge_fundamentals(daily, fundamentals)
    # 官方日频 PE 优先保留；缺失时才用周频 PE 填充
    assert merged["pe_ttm"].iloc[0] == pytest.approx(12.0)
    assert merged["pe_ttm"].iloc[1] == pytest.approx(13.5)
    assert merged["pb"].tolist() == pytest.approx([1.3, 1.4])
    assert merged["roe"].tolist() == pytest.approx([9.5, 10.0])


def test_danjuan_latest_keeps_official_values() -> None:
    from indexval.cli import _danjuan_latest_frame

    detail = {
        "date": pd.Timestamp("2026-12-01"),
        "pe": 13.6,
        "dy_pct": 2.95,
    }
    official = {
        "date": pd.Timestamp("2026-12-02"),
        "pe1": 13.98,
        "pe2": 15.34,
        "dy1": None,
        "dy2": None,
    }
    frame = _danjuan_latest_frame(detail, official)
    row = frame.iloc[0]
    assert row["date"] == pd.Timestamp("2026-12-02")
    assert row["pe1"] == pytest.approx(13.98)
    assert row["pe2"] == pytest.approx(15.34)
    assert row["dy1"] == pytest.approx(2.95)


def test_index_daily_volume_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_daily.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "date": [pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-02")],
            "close": [4000.0, 4010.0],
            "pe_ttm": [13.0, 13.1],
            "volume": [1.0e8, 1.2e8],
            "turnover": [5.0e9, 6.0e9],
            "cons_number": [300, 300],
        }
    )
    assert db.upsert_index_daily(conn, "csi300", frame) == 2
    loaded = db.load_index_daily(conn, "csi300")
    assert loaded["volume"].tolist() == pytest.approx([1.0e8, 1.2e8])
    assert loaded["turnover"].tolist() == pytest.approx([5.0e9, 6.0e9])
    conn.close()


def test_industry_metrics_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_industry_metrics.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "universe": ["us", "emerging"],
            "industry": ["Banks (Regional)", "Software (Internet)"],
            "n_firms": [100.0, 50.0],
            "beta": [0.6, 1.4],
            "cost_of_equity": [5.7, 13.3],
            "cost_of_capital": [5.0, 12.2],
            "growth_pct": [6.2, -1.5],
            "updated_at": [pd.Timestamp("2026-01-05"), pd.Timestamp("2026-01-05")],
        }
    )
    assert db.upsert_industry_metrics(conn, frame) == 2
    loaded = db.load_industry_metrics(conn)
    assert len(loaded) == 2
    values = {
        row["universe"]: row["cost_of_equity"] for _, row in loaded.iterrows()
    }
    assert values["us"] == pytest.approx(5.7)
    assert values["emerging"] == pytest.approx(13.3)
    # 重复写入覆盖而不是新增
    db.upsert_industry_metrics(conn, frame.head(1).assign(cost_of_equity=[6.0]))
    loaded = db.load_industry_metrics(conn, universe="us")
    assert len(loaded) == 1
    assert loaded["cost_of_equity"].iloc[0] == pytest.approx(6.0)
    conn.close()


def test_external_valuation_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_external.duckdb")
    db.init_schema(conn)
    rows = [
        {
            "source": "factset",
            "name": "sp500_forward_pe",
            "label": "标普500 未来12个月PE",
            "value": 17.5,
            "as_of": pd.Timestamp("2026-12-04").date(),
        }
    ]
    assert db.upsert_external_valuation(conn, rows) == 1
    loaded = db.load_external_valuation(conn, source="factset")
    assert loaded["sp500_forward_pe"]["value"] == pytest.approx(17.5)
    assert loaded["sp500_forward_pe"]["as_of"] == pd.Timestamp("2026-12-04").date()
    assert db.load_external_valuation(conn, source="other") == {}
    conn.close()


def test_stock_sector_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_stock_sector.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "ticker": ["aapl", "msft"],
            "sector": ["Technology", "Technology"],
            "industry": ["Computer Manufacturing", "Software"],
        }
    )
    assert db.upsert_stock_sectors(conn, frame) == 2
    loaded = db.load_stock_sectors(conn, ["AAPL", "NVDA"])
    assert len(loaded) == 1
    assert loaded["ticker"].iloc[0] == "AAPL"
    assert loaded["sector"].iloc[0] == "Technology"
    conn.close()


def test_industry_growth_roundtrip(tmp_path) -> None:
    conn = db.connect(tmp_path / "test_industry_growth.duckdb")
    db.init_schema(conn)
    frame = pd.DataFrame(
        {
            "industry_code": ["000992", "000993"],
            "growth_pct": [3.2, 8.5],
            "n_years": [10.0, 10.0],
            "updated_at": [pd.Timestamp("2026-12-11"), pd.Timestamp("2026-12-11")],
        }
    )
    assert db.upsert_industry_growth(conn, frame) == 2
    loaded = db.load_industry_growth(conn)
    assert len(loaded) == 2
    values = {row["industry_code"]: row["growth_pct"] for _, row in loaded.iterrows()}
    assert values["000992"] == pytest.approx(3.2)
    db.upsert_industry_growth(conn, frame.head(1).assign(growth_pct=[3.5]))
    loaded = db.load_industry_growth(conn)
    assert len(loaded) == 2
    conn.close()
