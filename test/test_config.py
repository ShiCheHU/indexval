"""配置加载测试。"""

from __future__ import annotations

import pytest

from indexval.config import (
    ConfigError,
    load_indices,
    load_settings,
    select_indices,
)


def test_settings_defaults() -> None:
    settings = load_settings()
    assert settings.valuation.method == "graham"
    assert settings.graham.base_pe == pytest.approx(8.5)
    assert settings.graham.growth_multiplier == pytest.approx(2.0)
    assert settings.graham.bond_adjustment == pytest.approx(4.4)
    assert settings.graham.growth_max_pct == pytest.approx(15.0)
    assert settings.graham.conclusion_mode == "absolute"
    assert settings.valuation.percentile_windows_years == (5, 10, None)
    assert settings.valuation.dividend_yield_lookback_days == 252
    assert settings.score.weights["pe_percentile"] == pytest.approx(1.0)
    assert [label for _, label in settings.score.bands] == ["低估", "偏低", "合理", "偏高", "高估"]
    assert settings.risk.window_years == 1
    assert settings.sentiment.window_days == 30
    assert settings.sentiment.baseline_years == pytest.approx(3.0)


def test_indices_registry() -> None:
    indices = load_indices()
    assert len(indices) == 23
    by_id = {item.id: item for item in indices}
    assert by_id["csi300"].index_code == "000300"
    assert by_id["csi300"].total_return_code == "H00300"
    assert by_id["csi300"].danjuan_code == "SH000300"
    assert by_id["csi300"].category == "大盘"
    assert by_id["csi300"].sort_order == 10
    assert by_id["csi_dlv"].category == "红利"
    assert by_id["hstech"].category == "科技"
    assert by_id["csi_a50"].index_code == "930050"
    assert by_id["csi_a50"].total_return_code == "930050CNY010"
    assert by_id["csi_dlv"].total_return_code == "H20269"
    assert by_id["csi_dlv"].danjuan_code == "CSIH30269"
    assert by_id["csi300_dlv"].index_code == "930740"
    assert by_id["csi_dlv"].index_code == "H30269"
    assert by_id["star50"].index_code == "000688"
    assert by_id["star50"].total_return_code == "000688CNY01"
    assert by_id["chinext"].provider == "danjuan"
    assert by_id["chinext"].price_provider == "cni"
    assert by_id["csi800"].index_code == "000906"
    assert by_id["cicc300"].index_code == "931069"
    assert by_id["ndx100"].provider == "danjuan"
    assert by_id["ndx100"].price_code == "NDX"
    assert by_id["ndx100"].volume_code == "QQQ"
    assert by_id["sp500"].price_code == "SPY"
    assert by_id["sp500"].price_asset_class == "etf"
    assert by_id["hstech"].provider == "danjuan"
    assert by_id["hstech"].price_code == "02083.00"
    assert by_id["hstech"].total_return_code == "12083.00"
    assert by_id["hstech"].funds.etf == "513180"
    enabled = [item.id for item in indices if item.enabled]
    assert enabled == [
        "csi300",
        "csi_a50",
        "csi500",
        "star50",
        "chinext",
        "csi300_dlv",
        "csi_dlv",
        "csi800",
        "cicc300",
        "sp500",
        "ndx100",
        "hstech",
        "csi_all",
        "csi_liquor",
        "csi_medical",
        "csi_cons_dlv",
        "spx_cn_div",
        "cgb_7_10y",
        "spyd",
        "sdy",
        "nobl",
        "schd",
        "dvy",
    ]


def test_select_indices() -> None:
    indices = load_indices()
    selected = select_indices(indices, ids=["csi300", "csi500"])
    assert [item.id for item in selected] == ["csi300", "csi500"]
    with pytest.raises(ConfigError):
        select_indices(indices, ids=["unknown"])
    sp500 = select_indices(indices, ids=["sp500"])
    assert sp500[0].id == "sp500"
    assert select_indices(indices, ids=["sp500"], include_disabled=True)[0].id == "sp500"
    by_id = {item.id: item for item in indices}
    assert by_id["csi_all"].index_code == "000985"
    assert by_id["csi_liquor"].index_code == "399997"
    assert by_id["csi_medical"].index_code == "399989"
    assert by_id["csi_cons_dlv"].danjuan_code == "CSIH30094"
    assert by_id["spx_cn_div"].danjuan_code == "CSPSADRP"
    assert by_id["spx_cn_div"].price_provider == "eastmoney"
    assert by_id["cgb_7_10y"].asset_class == "bond"
    assert by_id["csi300"].asset_class == "equity"
    for etf_id in ("spyd", "sdy", "nobl", "schd", "dvy"):
        assert by_id[etf_id].provider == "etf"
        assert by_id[etf_id].asset_class == "etf"
        assert by_id[etf_id].price_provider == "nasdaq"
        assert by_id[etf_id].price_asset_class == "etf"
        assert by_id[etf_id].category == "红利"


def test_industry_damodaran_settings() -> None:
    settings = load_settings()
    industry = settings.industry
    assert industry.damodaran_default_universe == "emerging"
    assert industry.damodaran_us_markets == ("US",)
    assert industry.damodaran_min_spread_pct == 2.5
    assert industry.damodaran_fallback_to_index_growth is True
    assert industry.damodaran_use_for_conclusion is True
    # 单字符串与列表两种映射形式
    assert industry.label_map["银行"] == "Banks (Regional)"
    assert isinstance(industry.label_map["金融業"], list)
    assert industry.label_map["Technology"] == [
        "Semiconductor",
        "Software (System & Application)",
        "Computers/Peripherals",
    ]
    assert industry.label_map["資訊科技業"] == "Software (Internet)"
