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
