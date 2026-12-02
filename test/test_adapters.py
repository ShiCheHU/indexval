"""数据源解析器测试（不访问网络）。"""

from __future__ import annotations

from io import BytesIO

import pandas as pd
import pytest

from indexval.adapters.csindex import (
    parse_index_perf,
    parse_indicator,
    parse_weights,
)
from indexval.adapters.qqq import parse_qqq_holdings
from indexval.adapters.rates import parse_eastmoney_yields


def test_parse_index_perf() -> None:
    payload = {
        "success": True,
        "data": [
            {"tradeDate": "20260105", "close": 4000.0, "peg": 13.5, "consNumber": 300},
            {"tradeDate": "20260106", "close": 4010.0, "peg": None, "consNumber": 300},
        ],
    }
    frame = parse_index_perf(payload)
    assert frame["date"].tolist() == [pd.Timestamp("2026-01-05"), pd.Timestamp("2026-01-06")]
    assert frame["close"].tolist() == pytest.approx([4000.0, 4010.0])
    assert frame["pe_ttm"].iloc[0] == pytest.approx(13.5)
    assert pd.isna(frame["pe_ttm"].iloc[1])


def test_parse_index_perf_empty() -> None:
    frame = parse_index_perf({"success": True, "data": []})
    assert frame.empty
    assert list(frame.columns) == ["date", "close", "pe_ttm", "cons_number"]


def test_parse_indicator() -> None:
    raw = pd.DataFrame(
        {
            "日期Date": [20260105, 20260106],
            "指数代码Index Code": [300, 300],
            "指数中文全称Chinese Name(Full)": ["沪深300指数", "沪深300指数"],
            "指数中文简称Index Chinese Name": ["沪深300", "沪深300"],
            "指数英文全称English Name(Full)": ["CSI 300", "CSI 300"],
            "指数英文简称Index English Name": ["CSI 300", "CSI 300"],
            "市盈率1（总股本）P/E1": [13.5, 13.6],
            "市盈率2（计算用股本）P/E2": [14.5, 14.6],
            "股息率1（总股本）D/P1": [3.0, 3.1],
            "股息率2（计算用股本）D/P2": [2.7, 2.8],
        }
    )
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        raw.to_excel(writer, index=False)
    frame = parse_indicator(buffer.getvalue())
    assert frame["date"].tolist() == [pd.Timestamp("2026-01-05"), pd.Timestamp("2026-01-06")]
    assert frame["pe1"].tolist() == pytest.approx([13.5, 13.6])
    assert frame["dy1"].iloc[-1] == pytest.approx(3.1)


def test_parse_weights() -> None:
    raw = pd.DataFrame(
        {
            "日期Date": [20260105],
            "指数代码Index Code": [300],
            "指数名称Index Name": ["沪深300"],
            "指数英文名称Index Name En": ["CSI 300"],
            "成份券代码Constituent Code": [1],
            "成份券名称Constituent Name": ["平安银行"],
            "成份券英文名称Constituent Name En": ["PAB"],
            "交易所Exchange": ["深圳证券交易所"],
            "交易所英文名称Exchange En": ["SZSE"],
            "权重(%)weight": [0.5],
        }
    )
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        raw.to_excel(writer, index=False)
    frame = parse_weights(buffer.getvalue())
    assert frame["stock_code"].iloc[0] == "000001"
    assert frame["weight"].iloc[0] == pytest.approx(0.5)


def test_parse_qqq_holdings() -> None:
    payload = {
        "effectiveDate": "2026-12-01",
        "holdings": [
            {
                "ticker": "AAPL",
                "issuerName": "Apple Inc",
                "units": 114138147,
                "percentageOfTotalNetAssets": 8.59,
                "securityTypeName": "Common Stock",
                "currency": "USD",
            },
            {
                "ticker": "NVDA",
                "issuerName": "NVIDIA Corp",
                "units": 188481211,
                "percentageOfTotalNetAssets": 7.9,
                "securityTypeName": "Common Stock",
                "currency": "USD",
            },
        ],
    }
    frame = parse_qqq_holdings(payload)
    assert len(frame) == 2
    assert frame["ticker"].tolist() == ["AAPL", "NVDA"]
    assert frame["date"].iloc[0].isoformat() == "2026-12-01"
    assert frame["weight_pct"].iloc[0] == pytest.approx(8.59)


def test_parse_eastmoney_yields() -> None:
    payload = {
        "result": {
            "data": [
                {"SOLAR_DATE": "2026-12-01", "EMM00166466": 1.56, "EMG00001310": 5.06},
                {"SOLAR_DATE": "2026-12-02", "EMM00166466": 1.55, "EMG00001310": None},
            ],
            "pages": 1,
        }
    }
    frame = parse_eastmoney_yields(payload)
    assert frame["date"].tolist() == [pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-02")]
    assert frame["cn_10y"].tolist() == pytest.approx([1.56, 1.55])
    assert pd.isna(frame["us_10y"].iloc[1])


def test_parse_danjuan_detail_and_history() -> None:
    from indexval.adapters.danjuan import (
        parse_danjuan_detail,
        parse_danjuan_history,
        parse_danjuan_valuation,
    )

    detail = {
        "data": {
            "name": "沪深300",
            "pe": 13.6,
            "pb": 1.35,
            "roe": 0.0993,
            "yeild": 0.0295,
            "pe_percentile": 0.6988,
            "pb_percentile": 0.2532,
            "ts": 1796140800000,
        }
    }
    parsed = parse_danjuan_detail(detail)
    assert parsed["date"] == pd.Timestamp("2026-12-01")
    assert parsed["pe"] == pytest.approx(13.6)
    assert parsed["roe_pct"] == pytest.approx(9.93)
    assert parsed["dy_pct"] == pytest.approx(2.95)
    assert parsed["pe_percentile"] == pytest.approx(69.88)

    pe_payload = {
        "data": {
            "index_eva_pe_growths": [
                {"pe": 13.0, "ts": 1701619200000},
                {"pe": 13.6, "ts": 1796140800000},
            ]
        }
    }
    pb_payload = {
        "data": {
            "index_eva_pb_growths": [
                {"pb": 1.3, "ts": 1701619200000},
                {"pb": 1.35, "ts": 1796140800000},
            ]
        }
    }
    roe_payload = {
        "data": {
            "index_eva_roe_growths": [
                {"roe": 0.099, "ts": 1701619200000},
                {"roe": 0.0993, "ts": 1796140800000},
            ]
        }
    }
    pe = parse_danjuan_history(pe_payload, "pe")
    assert pe.columns.tolist() == ["date", "pe_ttm"]
    assert pe["pe_ttm"].iloc[-1] == pytest.approx(13.6)

    _, history = parse_danjuan_valuation(
        detail, {"pe": pe_payload, "pb": pb_payload, "roe": roe_payload}
    )
    assert history.columns.tolist() == ["date", "pe_ttm", "pb", "roe"]
    assert history["roe"].iloc[-1] == pytest.approx(9.93)
    assert history["pb"].iloc[-1] == pytest.approx(1.35)


def test_parse_cni_history() -> None:
    from indexval.adapters.cni import parse_cni_history

    payload = {
        "data": {
            "item": ["timestamp", "current", "high", "open", "low", "close"],
            "data": [
                ["2026-12-01", 2470, 2528, 2494, 2459, 2469.09],
                ["2026-11-30", 2542, 2556, 2442, 2392, 2542.18],
            ],
        }
    }
    frame = parse_cni_history(payload)
    assert frame["date"].tolist() == [
        pd.Timestamp("2026-11-30"),
        pd.Timestamp("2026-12-01"),
    ]
    assert frame["close"].tolist() == pytest.approx([2542.18, 2469.09])


def test_parse_nasdaq_history() -> None:
    from indexval.adapters.nasdaq import parse_nasdaq_history

    payload = {
        "data": {
            "tradesTable": {
                "rows": [
                    {"date": "12/01/2026", "close": "27,523.77"},
                    {"date": "11/30/2026", "close": "27,065.43"},
                ]
            }
        }
    }
    frame = parse_nasdaq_history(payload)
    assert frame["date"].tolist() == [
        pd.Timestamp("2026-11-30"),
        pd.Timestamp("2026-12-01"),
    ]
    assert frame["close"].iloc[-1] == pytest.approx(27523.77)


def test_parse_hsi_history() -> None:
    from indexval.adapters.hsi import parse_hsi_history

    payload = {
        "data": [
            {
                "valueHistory": [
                    {"date": "2026-12-01", "close": "3587.07"},
                    {"date": "2026-12-02", "close": "3540.35"},
                ]
            }
        ]
    }
    frame = parse_hsi_history(payload)
    assert frame["date"].tolist() == [
        pd.Timestamp("2026-12-01"),
        pd.Timestamp("2026-12-02"),
    ]
    assert frame["close"].iloc[-1] == pytest.approx(3540.35)
