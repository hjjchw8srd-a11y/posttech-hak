import json
import sys
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from tests.credential_helpers import login_for, new_credentials

from app.config import Settings
from app.domain.calculations import adjacent_months
from app.domain.common import EquipmentRecord, RoleCode
from app.domain.equipment_energy import EnergyProfile
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.services import receipt_forecast
from app.services.equipment_energy import calculate_month, make_revision, retire_for_replacement
from app.storage.json_uow import JsonUnitOfWork

ORIGIN = {"Origin": "http://127.0.0.1:5173"}


def test_monthly_power_distinguishes_replacement_retirement_and_original_load() -> None:
    now = datetime.fromisoformat("2026-11-30T12:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=now)
    branch = snapshot.branches[0]
    actor_id = snapshot.users[0].id
    type_id = snapshot.equipment_types[0].id
    initial = EnergyProfile(
        effective_on=date(2026, 10, 5),
        power_w=Decimal(200),
        quantity=1,
        load_percent=Decimal(75),
        schedule_mode="custom",
        weekdays=(1, 2, 3, 4, 5),
        hours_per_day=Decimal(8),
        included_in_baseline=True,
    )
    revision = make_revision(initial, "computer", branch, None, actor_id, now)
    computer = EquipmentRecord(
        uuid4(),
        1,
        now,
        now,
        None,
        branch.id,
        "Existing",
        type_id,
        None,
        initial.effective_on,
        (revision,),
    )
    assert calculate_month((computer,), "2026-10")[1] == [(computer, Decimal(0))]

    start = date(2026, 10, 19)
    retired = retire_for_replacement(computer, start, actor_id, now)
    profile = initial.model_copy(
        update={
            "effective_on": start,
            "included_in_baseline": False,
        }
    )
    light = replace(
        computer,
        id=uuid4(),
        installed_on=start,
        replaces_equipment_id=computer.id,
        energy_history=(make_revision(profile, "lighting", branch, None, actor_id, now),),
    )
    power, items = calculate_month((retired, light), "2026-10")
    assert power == {"installed_equipment_kw": Decimal("-0.2"), "lighting_kw": Decimal("0.2")}
    assert dict((item.id, kwh) for item, kwh in items) == {
        computer.id: Decimal(-12),
        light.id: Decimal(12),
    }
    assert calculate_month((retired, light), "2026-09") == ({}, [])


def test_engineer_equipment_and_receipt_expectation(
    test_settings: Settings,
    monkeypatch: MonkeyPatch,
) -> None:
    clock = SimpleNamespace(now=lambda: datetime.fromisoformat("2026-11-30T12:00:00Z"))
    assert test_settings.state_file is not None
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    employee = next(user for user in snapshot.users if user.role_code == RoleCode.EMPLOYEE)
    owner = next(user for user in snapshot.users if user.role_code == RoleCode.NETWORK_OWNER)
    own = next(branch for branch in snapshot.branches if branch.id == employee.primary_branch_id)
    others = [branch for branch in snapshot.branches if branch.id != own.id]
    assigned, unassigned = [branch for branch in others if branch.network_id == owner.network_id][
        :2
    ]
    code = "OPS-0304"
    own = replace(own, dataset_code=code)
    snapshot = replace(
        snapshot,
        branches=tuple(own if branch.id == own.id else branch for branch in snapshot.branches),
    )
    resource = next(item for item in snapshot.resource_types if item.code == "electricity")
    uow = JsonUnitOfWork(test_settings.state_file, clock=clock)
    uow.write_initial_snapshot(snapshot)

    features = test_settings.state_file.parent / "features"
    test_settings.forecast_features_dir = features
    test_settings.forecast_python = Path(sys.executable)
    app = create_app(test_settings)
    app.state.clock = clock
    assert test_settings.state_file.exists()
    base = f"/api/v1/branches/{own.id}"
    receipts = f"{base}/receipts/{resource.id}"
    estimate = f"{base}/electricity-expectation"
    fake_electricity = {
        "passport": {"installed_equipment_kw": "3.0"},
        "months": {"2026-10": {"electricity": {"forecast": "300"}}},
    }
    period = "2026-10"
    for _ in range(36):
        data = fake_electricity["months"].setdefault(period, {}).setdefault("electricity", {})
        data["actual"] = "300"
        period, _ = adjacent_months(period)
    model_inputs = []

    def run_model(*_, input: bytes, **_options: object) -> SimpleNamespace:
        model_inputs.append(json.loads(input))
        return SimpleNamespace(stdout=b'{"forecast":"300"}')

    monkeypatch.setattr(receipt_forecast.subprocess, "run", run_model)
    monkeypatch.setattr(
        JsonUnitOfWork,
        "dataset_base",
        property(
            lambda _: SimpleNamespace(branch_view=lambda _: fake_electricity, holdout_month=None),
        ),
    )

    def login(client: TestClient, user_id: str) -> None:
        result = login_for(client, user_id, ORIGIN)
        assert result.status_code == 200, result.text

    with (
        TestClient(app) as owner_client,
        TestClient(app) as engineer,
        TestClient(app) as employee_ui,
    ):
        login(owner_client, str(owner.id))
        created = owner_client.post(
            "/api/v1/users",
            headers={**ORIGIN, "Idempotency-Key": str(uuid4())},
            json={
                **new_credentials(),
                "display_name": "Инженер теста",
                "role_code": "engineer",
                "active": True,
                "region_ids": [],
                "branch_ids": [str(own.id), str(assigned.id)],
            },
        )
        assert created.status_code == 201, created.text
        user_id = created.json()["id"]
        login(engineer, user_id)
        for branch, status in ((own, 200), (assigned, 200), (unassigned, 404)):
            assert engineer.get(f"/api/v1/branches/{branch.id}").status_code == status
        assert (
            engineer.put(
                receipts, headers=ORIGIN, params={"month": "2026-10"}, json={"quantity": "350"}
            ).status_code
            == 403
        )
        assert (
            engineer.patch(
                f"/api/v1/users/{user_id}",
                headers={**ORIGIN, "If-Match": '"1"'},
                json={"branch_ids": [str(unassigned.id)]},
            ).status_code
            == 403
        )

        types = engineer.get("/api/v1/catalogs/equipment-types").json()["items"]
        computer = next(item for item in types if item["code"] == "computer")
        profile = {
            "effective_on": "2026-10-05",
            "power_w": "200",
            "load_percent": "75",
            "schedule_mode": "custom",
            "hours_per_day": "8",
            "weekdays": [1, 2, 3, 4, 5],
            "included_in_baseline": False,
            "quantity": 1,
        }
        preview = engineer.post(
            f"{base}/equipment-preview",
            params={"month": "2026-10", "equipment_type_id": computer["id"]},
            headers=ORIGIN,
            json=profile,
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["equipment_kwh"] == "24"
        assert Decimal(preview.json()["power_kw"]["installed_equipment_kw"]) == Decimal("3.2")
        equipment = {
            "branch_id": str(own.id),
            "name": "Компьютер 200 Вт",
            "serial_number": None,
            "equipment_type_id": computer["id"],
            "installed_on": profile["effective_on"],
            "energy": profile,
        }
        headers = {**ORIGIN, "Idempotency-Key": str(uuid4())}
        assert (
            owner_client.post("/api/v1/equipment", json=equipment, headers=headers).status_code
            == 403
        )
        saved = engineer.post("/api/v1/equipment", json=equipment, headers=headers)
        assert saved.status_code == 201, saved.text
        assert (
            engineer.post("/api/v1/equipment", json=equipment, headers=headers).json()
            == saved.json()
        )
        assert created.headers["ETag"] == '"1"'
        current_etag = owner_client.get(f"/api/v1/users/{user_id}").headers["etag"]
        removed = owner_client.patch(
            f"/api/v1/users/{user_id}",
            headers={**ORIGIN, "If-Match": current_etag},
            json={"branch_ids": [str(own.id)]},
        )
        assert removed.status_code == 200, removed.text
        assert engineer.get(f"/api/v1/branches/{assigned.id}").status_code == 401
        login(engineer, user_id)
        assert engineer.get(f"/api/v1/branches/{assigned.id}").status_code == 404

        login(employee_ui, str(employee.id))
        before = employee_ui.get(estimate, params={"month": "2026-10"}).json()
        assert before["quantity"] == "324"
        assert before["actual_quantity"] is None
        saved_receipt = employee_ui.put(
            receipts,
            headers=ORIGIN,
            params={"month": "2026-10"},
            json={"quantity": "350"},
        )
        assert saved_receipt.status_code == 200, saved_receipt.text
        after = employee_ui.get(estimate, params={"month": "2026-10"}).json()
        assert (after["quantity"], after["actual_quantity"], after["deviation_kwh"]) == (
            "324",
            "350",
            "26",
        )
        september = employee_ui.get(estimate, params={"month": "2026-09"}).json()
        assert september["equipment_kwh"] == "0"
        assert september["quantity"] is None

        (features / "electricity").mkdir(parents=True)
        (features / "electricity" / f"{code}.csv").write_text("stub", encoding="utf-8")
        for _ in range(2):
            result = employee_ui.get(estimate, params={"month": "2026-10"}).json()
            assert (result["quantity"], result["source"]) == ("324", "model")
        assert len(model_inputs) == 1
        assert "2026-10" not in model_inputs[0]

        next_month = employee_ui.get(
            f"{base}/receipt-forecast",
            params={"month": "2026-10", "resource_type_id": str(resource.id)},
        ).json()
        assert next_month["month"] == "2026-11"
        assert len(model_inputs) == 2
        assert Decimal(model_inputs[1]["2026-10"]) == Decimal("326")

        update = engineer.patch(
            f"/api/v1/equipment/{saved.json()['id']}",
            headers={**ORIGIN, "If-Match": saved.headers["ETag"]},
            json={"energy": {**profile, "effective_on": "2026-11-01", "power_w": "400"}},
        )
        assert update.status_code == 200, update.text
        october = employee_ui.get(estimate, params={"month": "2026-10"}).json()
        assert (october["quantity"], october["equipment_kwh"]) == ("324", "24")
        assert len(model_inputs) == 2
