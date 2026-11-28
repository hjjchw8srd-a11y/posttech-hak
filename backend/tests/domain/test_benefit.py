from dataclasses import replace
from decimal import Decimal

import pytest

from app.domain.common import AnalyticKind
from app.services import demo_benefit
from app.services.benefit import BenefitObservation, calculate_benefit


def test_water_comparison_adjusts_visits_and_preserves_unknown_money() -> None:
    target = BenefitObservation(
        "target", "100001", ("standard",), Decimal(100), Decimal(31),
        visitors=Decimal(300), tariff_status="changed",
    )
    peer = replace(
        target, identifier="peer", label="100002", quantity=Decimal(10), visitors=Decimal(100),
    )

    def compare(observation: BenefitObservation):
        return calculate_benefit(
            observation, [peer], resource=AnalyticKind.WATER, resource_name="Вода",
            unit="m3", month="2025-01", mode="actual", fraction_pct=100,
        )

    result = compare(target)
    assert (result.expected, result.excess, result.amount_rub) == ("30", "1", None)
    assert result.tariff_status == "changed"
    assert compare(replace(target, tariff_status="missing")).amount_rub is None
    assert compare(replace(target, visitors=None)).reason == "missing_visitors"
    assert compare(replace(target, cohort=("different",))).reason == "no_peers"


def test_demo_forecast_ignores_target_month_meter_readings_and_comfort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    month = "2025-01"
    resource = AnalyticKind.HEAT
    before = demo_benefit.demo_benefit("OPS-0004", resource, month, "forecast", 50)
    original = demo_benefit._rows

    def changed_rows(archive, table):
        assert table != "resource_intervals"
        for row in original(archive, table):
            if table == "heat_room_temperatures" and row["month"] == f"{month}-01":
                row["temperature_c"] = "-20"
            yield row

    monkeypatch.setattr(demo_benefit, "_rows", changed_rows)
    demo_benefit._demo_month.cache_clear()
    try:
        after = demo_benefit.demo_benefit("OPS-0004", resource, month, "forecast", 50)
        assert after == before
        assert after.saving_rub == "163.51"
    finally:
        demo_benefit._demo_month.cache_clear()
