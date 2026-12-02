"""综合估值温度测试。"""

from __future__ import annotations

import math

import pytest

from indexval.compute.score import band_for_value, valuation_temperature


def test_temperature_renormalizes_missing_components() -> None:
    result = valuation_temperature(
        components={"a": 80.0, "b": 60.0},
        weights={"a": 1.0, "b": 1.0, "c": 2.0},
    )
    assert result.score == pytest.approx(70.0)
    assert result.coverage == pytest.approx(0.5)
    assert set(result.used_components) == {"a", "b"}


def test_temperature_without_components_is_nan() -> None:
    result = valuation_temperature({}, {"a": 1.0})
    assert math.isnan(result.score)
    assert result.coverage == 0.0


def test_temperature_rejects_negative_weight() -> None:
    with pytest.raises(ValueError):
        valuation_temperature({"a": 50}, {"a": -1})


def test_band_for_value() -> None:
    bands = ((20, "低估"), (40, "偏低"), (60, "合理"), (80, "偏高"), (100, "高估"))
    assert band_for_value(10, bands) == "低估"
    assert band_for_value(30, bands) == "偏低"
    assert band_for_value(90, bands) == "高估"
    assert band_for_value(float("nan"), bands) == "数据不足"
