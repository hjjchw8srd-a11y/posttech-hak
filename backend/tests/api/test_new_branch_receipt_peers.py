from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.common import (
    CustomFieldEntityType,
    MonthlyReceiptRecord,
    RoleCode,
    VisitorRecord,
)
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

ORIGIN = {"Origin": "http://127.0.0.1:5173"}


def headers() -> dict[str, str]:
    return {**ORIGIN, "Idempotency-Key": str(uuid4())}


def test_first_receipt_compares_each_resource_without_branch_history(
    test_settings: Settings,
) -> None:
    now = datetime.fromisoformat("2026-11-29T12:00:00Z")
    clock = SimpleNamespace(now=lambda: now)
    snapshot, _ = build_seed_snapshot(as_of=now)
    assert test_settings.state_file is not None
    owner = next(item for item in snapshot.users if item.role_code == RoleCode.NETWORK_OWNER)
    prototype = next(
        branch for branch in snapshot.branches if branch.network_id == owner.network_id
    )
    peers = tuple(
        replace(
            prototype,
            id=uuid4(),
            postal_code=f"98000{i}",
            area_m2=Decimal(100),
            heated_area_m2=Decimal(50),
            placement_type="embedded",
            responsible_user_ids=(),
            photo_ids=(),
        )
        for i in range(5)
    )
    resources = {
        resource.code: resource.id
        for resource in snapshot.resource_types
        if resource.code in {"electricity", "gas", "heat", "water"}
    }
    seed_fields = [
        {"definition_id": str(field.id), "value": False}
        for field in snapshot.custom_field_definitions
        if field.entity_type is CustomFieldEntityType.BRANCH and field.required and field.active
    ]
    analog_facts = [(resource_id, "2025-10", 100) for resource_id in resources.values()]
    analog_facts.append((resources["heat"], "2026-10", 125))
    uow = JsonUnitOfWork(test_settings.state_file, clock=clock)
    uow.write_initial_snapshot(
        replace(
            snapshot,
            branches=(*snapshot.branches, *peers),
            meter_readings=(),
            monthly_receipts=tuple(
                MonthlyReceiptRecord(
                    uuid4(),
                    1,
                    now,
                    now,
                    None,
                    peer.id,
                    resource_id,
                    period,
                    Decimal(quantity),
                    None,
                )
                for peer in peers
                for resource_id, period, quantity in analog_facts
            ),
            visitor_statistics=(
                *snapshot.visitor_statistics,
                *(
                    VisitorRecord(uuid4(), 1, now, now, None, peer.id, "2025-10", 100)
                    for peer in peers
                ),
            ),
        )
    )
    configured = create_app(test_settings)
    configured.state.clock = clock
    payload = {
        "postal_code": "980010",
        "address": "Отделение для теста",
        "settlement_id": str(prototype.settlement_id),
        "branch_type_id": str(prototype.branch_type_id),
        "area_m2": "120",
        "heated_area_m2": "80",
        "placement_type": "embedded",
        "floors": prototype.floors,
        "weekly_open_hours": str(prototype.weekly_open_hours),
        "timezone": prototype.timezone,
        "heating_kind": prototype.heating_kind.value,
        "schedule": [
            {"weekday": day.weekday, "open": day.open, "close": day.close}
            for day in prototype.schedule
        ],
        "responsible_user_ids": [],
        "custom_values": seed_fields,
    }

    with TestClient(configured) as owner_client, TestClient(configured) as employee_client:
        assert (
            owner_client.post(
                "/api/v1/auth/demo-session",
                headers=ORIGIN,
                json={"user_id": str(owner.id)},
            ).status_code
            == 200
        )
        incomplete = {key: value for key, value in payload.items() if key != "heated_area_m2"}
        assert (
            owner_client.post("/api/v1/branches", json=incomplete, headers=headers()).status_code
            == 422
        )
        invalid = owner_client.post(
            "/api/v1/branches",
            json={**payload, "heated_area_m2": "121"},
            headers=headers(),
        )
        assert invalid.status_code == 422
        created = owner_client.post("/api/v1/branches", headers=headers(), json=payload)
        assert created.status_code == 201, created.text
        branch = created.json()
        assert branch["heated_area_m2"] == "80"
        assert branch["placement_type"] == "embedded"
        base = f"/api/v1/branches/{branch['id']}"
        user = owner_client.post(
            "/api/v1/users",
            headers=headers(),
            json={
                "display_name": "Сотрудник нового ОПС",
                "role_code": "employee",
                "branch_ids": [branch["id"]],
                "region_ids": [],
                "active": True,
            },
        )
        assert user.status_code == 201, user.text
        assert (
            employee_client.post(
                "/api/v1/auth/demo-session",
                headers=ORIGIN,
                json={"user_id": user.json()["id"]},
            ).status_code
            == 200
        )

        month = {"month": "2026-10"}
        for kind, resource_id in resources.items():
            save = employee_client.put(
                f"{base}/receipts/{resource_id}",
                headers=ORIGIN,
                params=month,
                json={"quantity": "200"},
            )
            assert save.status_code == 200, save.text
            if kind == "water":
                before = employee_client.get(
                    f"{base}/receipt-expectation",
                    params={**month, "resource_type_id": resource_id},
                ).json()
                assert before["reason"] == "visitors_missing" and before["actual_quantity"] == "200"
                visitors = employee_client.post(
                    "/api/v1/visitors",
                    headers=headers(),
                    json={
                        "branch_id": branch["id"],
                        "month": month["month"],
                        "visitors": 50,
                    },
                )
                assert visitors.status_code == 201, visitors.text
            if kind == "electricity":
                url = f"{base}/electricity-expectation"
                params = month
                difference_key = "deviation_kwh"
            else:
                url = f"{base}/receipt-expectation"
                params = {**month, "resource_type_id": resource_id}
                difference_key = "deviation_quantity"
            expected = {"electricity": 120, "heat": 200, "gas": 160, "water": 50}[kind]
            reference = "2026-10" if kind == "heat" else "2025-10"
            for client in (owner_client, employee_client):
                result = client.get(url, params=params)
                assert result.status_code == 200, result.text
                values = result.json()
                assert values["source"] == "peer_median" and values["peer_count"] == 5
                assert values["month"] == "2026-10" and values["peer_month"] == reference
                assert values["quantity"] == str(expected) and values["actual_quantity"] == "200"
                assert values[difference_key] == str(200 - expected)
