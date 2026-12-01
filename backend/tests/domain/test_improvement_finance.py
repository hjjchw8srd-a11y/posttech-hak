from decimal import Decimal as D

import pytest

from app.domain.common import HeatingKind
from app.domain.improvement_finance import bill, calculate_estimate
from app.schemas.improvements import EstimateInput, MonthlyTariff
from app.seed.improvement_catalog import improvement_catalog


def led(hours=3000, **overrides):
    return {
        "catalog_id": "01",
        "target": "Зал",
        "quantity": 10,
        "parameters": {"before_w": 72, "after_w": 36, "hours": hours},
        "budget": {"equipment_rub": 1700, "installation_rub": 800, "annual_service_rub": 0},
        **overrides,
    }


def estimate(*measures, rates=None, **options):
    return calculate_estimate(
        EstimateInput.model_validate(
            {
                "start_month": "2026-01",
                "measures": measures,
                "tariffs": rates
                if rates is not None
                else {
                    "electricity": {"rate": {"kind": "linear", "unit_price": 8}},
                },
                **options,
            }
        ),
        HeatingKind.GAS,
    )


def test_lighting_business_cases_and_catalog():
    catalog = improvement_catalog()
    assert set(catalog) == {f"{i:02d}" for i in range(1, 51)}
    assert all(item.life_years and item.installation_rub.low > 0 for item in catalog.values())
    assert len(catalog["31"].sources) == 2
    quote = estimate(led())
    assert quote.status == "profitable"
    assert quote.investment_rub == 25000
    assert quote.lines[0].effects[0].savings == 1080
    assert quote.scenarios[1].annual_net_rub == 8640
    assert quote.scenarios[1].payback_months == 35
    assert quote.lines[0].break_even_hours > 0
    assert estimate(led(300)).status == "unprofitable"
    assert estimate(led(300), discount_rate=0).scenarios[1].horizon_npv_rub == -18088
    assert estimate(led(1300), discount_rate=0).status == "conditional"


def test_tariff_gap_fixed_and_tiered():
    assert estimate(led(), rates={}).status == "missing"
    fixed = estimate(
        led(),
        rates={
            "electricity": {
                "rate": {
                    "kind": "fixed",
                    "fixed_rub": 1000,
                }
            }
        },
    )
    assert fixed.lines[0].effects[0].savings == 1080
    assert fixed.scenarios[1].annual_net_rub == 0
    tariff = MonthlyTariff.model_validate(
        {
            "kind": "tiers",
            "fixed_rub": 10,
            "tiers": [
                {"up_to": 100, "price": 5},
                {"price": 10},
            ],
        }
    )
    assert bill(D(120), tariff) - bill(D(90), tariff) == 250


def test_overlap_exclusive_and_added_resource():
    sensors = {
        "catalog_id": "03",
        "target": "Зал",
        "quantity": 10,
        "parameters": {"before_w": 72, "after_w": 72, "hours": 3000, "after_hours": 1500},
    }
    package = estimate(led(), sensors)
    assert package.first_year[0].resources[0].savings == 135
    assert sum(month.resources[0].savings for month in package.first_year) == 1620
    assert (
        estimate(
            {"catalog_id": "39", "target": "WC"},
            {
                "catalog_id": "40",
                "target": "WC",
            },
        ).status
        == "inapplicable"
    )

    gas = {"resource": "gas", "before": [10] * 12, "after": [0] * 12}
    electric = {"resource": "electricity", "before": [0] * 12, "after": [12] * 12}
    alternative = estimate(
        {
            "action": "replace",
            "target": "ГВС",
            "effects": [gas, electric],
            "budget": {"equipment_rub": 0, "installation_rub": 200, "life_months": 96},
        },
        rates={
            "gas": {"rate": {"kind": "linear", "unit_price": 7}},
            "electricity": {"rate": {"kind": "linear", "unit_price": 8}},
        },
    )
    assert alternative.scenarios[1].annual_net_rub == -312
    assert alternative.status == "unprofitable"


def test_payback_is_capped_and_regulatory_maintenance_is_calculated_separately():
    body = {
        "action": "maintain",
        "target": "Фильтр",
        "effects": [
            {"resource": "electricity", "before": [10] * 12, "after": [0] * 12},
        ],
        "budget": {"installation_rub": 800, "life_months": 12, "annual_service_rub": 160},
    }
    assert estimate(body, discount_rate=0).scenarios[1].payback_months == 10
    assert estimate(body, discount_rate=0).scenarios[1].annual_net_rub == 800
    assert estimate(body, lease_months=9).scenarios[1].payback_months is None
    body["budget"]["installation_rub"] = 960
    body["budget"]["annual_service_rub"] = 0
    assert estimate(body, discount_rate=0).scenarios[1].payback_months == 12


@pytest.mark.parametrize(
    "heating, status",
    [
        (HeatingKind.CENTRAL, "inapplicable"),
        (HeatingKind.OTHER, "missing"),
    ],
)
def test_gas_compatibility(heating, status):
    result = calculate_estimate(
        EstimateInput.model_validate(
            {
                "start_month": "2026-01",
                "measures": [{"catalog_id": "31", "target": "Котёл"}],
            }
        ),
        heating,
    )
    assert result.status == status
    assert result.reasons
