from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.routes.analytics import get_benefit
from app.domain.common import AnalyticKind, NotFoundError
from app.schemas.analytics import BenefitDTO


@pytest.mark.parametrize(
    "use_demo,expected",
    [(True, [AnalyticKind.HEAT]), (False, [AnalyticKind.HEAT, AnalyticKind.WATER])],
)
def test_dataset_actual_benefit_filters_only_demo_resource(monkeypatch, use_demo, expected):
    branch_id = uuid4()
    scope = SimpleNamespace(allows_branch_id=lambda value: value == branch_id)
    auth = SimpleNamespace(scope=scope, snapshot=SimpleNamespace(is_demo=True))
    base = SimpleNamespace(branch_codes={branch_id: "OPS-0057"})
    clock = SimpleNamespace(now=lambda: datetime(2026, 11, 30, tzinfo=UTC))
    common = dict(
        branch_label="900057",
        resource_name="Ресурс",
        unit="gcal",
        month="2025-01",
        mode="actual",
        is_demo=True,
        quantity="10",
        expected="8",
        excess="2",
        tariff="1",
        tariff_status="single",
        amount_rub="2.00",
        saving_rub="2.00",
        fraction_pct=100,
        peer_count=5,
        leader_label="900001",
        denominator="Площадь",
        reason=None,
        hypothesis=None,
        action=None,
        evidence=None,
    )
    items = [
        BenefitDTO(resource=kind, **common) for kind in (AnalyticKind.HEAT, AnalyticKind.WATER)
    ]
    monkeypatch.setattr("app.api.routes.analytics.actual_branch_benefits", lambda *args: items)
    result = get_benefit(
        "2025-01",
        auth,
        clock,
        SimpleNamespace(dataset_base=base),
        branch_id=None if use_demo else branch_id,
        demo_branch="OPS-0057" if use_demo else None,
        resource="heat",
    )
    assert [item.resource for item in result.items] == expected
    if use_demo:
        scope.allows_branch_id = lambda value: False
        with pytest.raises(NotFoundError):
            get_benefit(
                "2025-01",
                auth,
                clock,
                SimpleNamespace(dataset_base=base),
                demo_branch="OPS-0057",
                branch_id=None,
                resource="heat",
            )
