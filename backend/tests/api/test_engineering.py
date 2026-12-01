from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for

from app.domain.calculations import month_period_bounds_utc
from app.domain.clock import FixedClock
from app.domain.common import EquipmentRecord, MonthlyReceiptRecord, RoleCode
from app.domain.improvement_finance import month_at
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.services.auth import SlidingWindowRateLimiter
from app.storage.json_uow import JsonUnitOfWork

ORIGIN = "http://127.0.0.1:5173"
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
ROOT = "/api/v1/engineering"


@pytest.fixture
def engineering_app(test_settings):
    snapshot, _ = build_seed_snapshot()
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    employee = next(u for u in snapshot.users if u.role_code == RoleCode.EMPLOYEE)
    first, second, other = tuple(
        b for b in snapshot.branches if b.network_id == owner.network_id and b.archived_at is None
    )[:3]
    engineer = replace(
        owner,
        id=uuid4(),
        role_code=RoleCode.ENGINEER,
        display_name="Инженер двух отделений",
        branch_ids=(first.id, second.id),
        region_ids=(),
    )
    uow = JsonUnitOfWork(test_settings.state_file)
    uow.write_initial_snapshot(replace(snapshot, users=(*snapshot.users, engineer)))
    app = create_app(test_settings)
    app.state.clock = FixedClock(NOW)
    app.state.login_limiter = SlidingWindowRateLimiter(clock=app.state.clock, limit=1000)
    return app, uow, owner, engineer, employee, first, second, other


def login(client, user):
    client.headers["Origin"] = ORIGIN
    response = login_for(client, str(user.id))
    assert response.status_code == 200, response.text


def accepted(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()


def test_assignment_diagnosis_and_technical_profile(engineering_app):
    app, uow, owner, engineer, employee, first, second, other = engineering_app
    snapshot = uow.read_snapshot()
    types = {t.code: t.id for t in snapshot.equipment_types}
    equipment = EquipmentRecord(
        uuid4(),
        1,
        NOW,
        NOW,
        None,
        first.id,
        "Приточная установка",
        types["ventilation"],
        None,
        None,
    )
    electric = next(r for r in snapshot.resource_types if r.analytic_kind.value == "electricity")
    receipts = []
    for index in range(12):
        month = month_at("2025-12", index)
        _start, end = month_period_bounds_utc(month, first.timezone)
        receipts.append(
            MonthlyReceiptRecord(
                uuid4(),
                1,
                end,
                end,
                None,
                first.id,
                electric.id,
                month,
                Decimal(150 if index in (10, 11) else 100),
                Decimal(1200 if index in (10, 11) else 800),
            )
        )
    test_meter_ids = {
        m.id
        for m in snapshot.meters
        if m.branch_id == first.id and m.resource_type_id == electric.id
    }
    uow.write_initial_snapshot(
        replace(
            snapshot,
            monthly_receipts=tuple(receipts),
            equipment=(*snapshot.equipment, equipment),
            meter_readings=tuple(
                r for r in snapshot.meter_readings if r.meter_id not in test_meter_ids
            ),
        ),
        allow_overwrite=True,
    )
    with TestClient(app) as client:
        login(client, engineer)
        assert len(accepted(client.get(f"{ROOT}/catalog"))["items"]) == 50
        first_url = f"{ROOT}/branches/{first.id}"
        assert client.get(f"{ROOT}/branches/{other.id}/diagnosis?month=2026-11").status_code == 404
        branches = accepted(client.get(f"{ROOT}/branches"))["items"]
        assert {b["id"] for b in branches} == {str(first.id), str(second.id)}
        assert next(b for b in branches if b["id"] == str(first.id))["declining"] == ["electricity"]

        profile = {"heating_billing": "fixed", "deviation_pct": {"electricity": 18}}
        assert (
            accepted(
                client.put(
                    f"{first_url}/profile",
                    json=profile,
                    headers={"If-Match": '"0"'},
                )
            )["version"]
            == 1
        )
        assert (
            client.put(
                f"{first_url}/profile",
                json=profile,
                headers={"If-Match": '"0"'},
            ).status_code
            == 412
        )
        inspection = {
            "equipment_id": str(equipment.id),
            "condition": "degraded",
            "observed_at": "2026-11-25T09:00:00Z",
            "note": "Сопоставимая подача воздуха",
            "measurements": [
                {"key": "filter_pressure_pa", "value": 230, "reference": 150},
                {"key": "airflow_m3h", "value": 300, "reference": 310},
            ],
        }
        headers = {"Idempotency-Key": str(uuid4())}
        assert (
            client.post(
                f"{ROOT}/branches/{second.id}/inspections",
                json=inspection,
                headers=headers,
            ).status_code
            == 404
        )
        saved = accepted(
            client.post(f"{first_url}/inspections", json=inspection, headers=headers), 201
        )
        assert saved == accepted(
            client.post(
                f"{first_url}/inspections",
                json=inspection,
                headers=headers,
            ),
            201,
        )
        diagnosis = accepted(client.get(f"{first_url}/diagnosis?month=2026-11"))
        row = diagnosis["resources"][0]
        assert row["status"] == "decline"
        assert Decimal(row["points"][-1]["actual"]) == 150
        assert diagnosis["tariffs"]["heat"]["rate"]["kind"] == "fixed"
        evidence = next(s for s in diagnosis["signals"] if s["key"] == "filter_pressure")
        assert evidence["state"] == "measured" and "230" in evidence["detail"]
        assert len(diagnosis["inspections"]) == 1
        open_month = accepted(client.get(f"{first_url}/diagnosis?month=2026-12"))
        assert open_month["resources"][0]["status"] == "missing"
        login(client, employee)
        assert client.get(f"{first_url}/diagnosis?month=2026-11").status_code == 403
        login(client, owner)
        assert client.get(f"{ROOT}/branches/{other.id}/diagnosis?month=2026-11").status_code == 200


def test_forecast_does_not_use_late_receipt_or_future_values():
    from app.schemas.engineering import ResourcePoint
    from app.services.technical_history import Observation, forecast_history

    series = []
    for offset in range(13):
        month = month_at("2025-01", offset)
        _, end = month_period_bounds_utc(month, "UTC")
        qty = 100 if offset < 11 else 999
        known_at = datetime(2026, 3, 1, tzinfo=UTC) if offset == 11 else end
        series.append(Observation(ResourcePoint(month=month, actual=qty), known_at))
    points, metrics = forecast_history(series, "electricity", "UTC")
    assert points[-1].expected == 100
    assert points[-1].actual == 999
    assert metrics.observations == 1
    assert metrics.seasonal_mae == 899
    assert metrics.interval_count > 0


def test_cost_increase_alone_does_not_trigger_inspection():
    from app.schemas.engineering import ResourcePoint
    from app.services.technical_condition import resolved_status
    from app.services.technical_history import Observation, forecast_history

    observations = []
    for offset in range(12):
        month = month_at("2025-01", offset)
        _, end = month_period_bounds_utc(month, "UTC")
        observations.append(
            Observation(
                ResourcePoint(
                    month=month,
                    actual=100,
                    unit_price=8 if offset < 10 else 16,
                    cost_rub=800 if offset < 10 else 1600,
                ),
                end,
            )
        )
    points, _ = forecast_history(observations, "electricity", "UTC")
    assert resolved_status(points, Decimal(15), "2025-12") == "normal"
    assert resolved_status(points, Decimal(15), "2026-01") == "missing"
    assert resolved_status(points[:1], Decimal(15), "2025-01") == "first_receipt"


def test_saved_catalogue_options_use_the_lighting_inventory(engineering_app):
    from app.domain.equipment_energy import EnergyProfile
    from app.services.equipment_energy import make_revision

    app, uow, _, engineer, _, branch, _, _ = engineering_app
    snapshot = uow.read_snapshot()
    kind = next(t for t in snapshot.equipment_types if t.code == "lighting")
    equip = []
    for label, hours in (("Зал", "10"), ("Подсобка", "1")):
        profile = EnergyProfile(
            effective_on=NOW.date().replace(month=1),
            power_w=120,
            quantity=10,
            load_percent=100,
            schedule_mode="custom",
            weekdays=(1, 2, 3, 4, 5),
            hours_per_day=Decimal(hours),
            included_in_baseline=True,
        )
        equip.append(
            EquipmentRecord(
                uuid4(),
                1,
                NOW,
                NOW,
                None,
                branch.id,
                label,
                kind.id,
                None,
                profile.effective_on,
                (make_revision(profile, "lighting", branch, None, engineer.id, NOW),),
            )
        )
    snapshot = replace(snapshot, equipment=(*snapshot.equipment, *equip))
    uow.write_initial_snapshot(snapshot, allow_overwrite=True)
    with TestClient(app) as client:
        login(client, engineer)
        for asset, hours in zip(equip, (1300, 400), strict=True):
            accepted(
                client.post(
                    f"{ROOT}/branches/{branch.id}/inspections",
                    headers={"Idempotency-Key": str(uuid4())},
                    json={
                        "equipment_id": str(asset.id),
                        "observed_at": "2026-10-25T09:00:00Z",
                        "condition": "degraded",
                        "measurements": [
                            {"key": "lighting_outside_hours", "value": hours, "reference": 100}
                        ],
                    },
                ),
                201,
            )
        result = accepted(
            client.get(
                f"{ROOT}/branches/{branch.id}/recommendations?month=2026-10",
            )
        )
        lighting = {
            entry["estimate"]["lines"][0]["target"]: entry["estimate"]["status"]
            for entry in result["candidates"]
            if entry["estimate"]["lines"][0]["catalog_id"] == "01"
        }
        assert lighting["Зал"] == "profitable", lighting
        assert lighting["Подсобка"] == "unprofitable", lighting
        relays = {
            entry["estimate"]["lines"][0]["target"]: entry
            for entry in result["candidates"]
            if entry["estimate"]["lines"][0]["catalog_id"] == "06"
        }
        hall = relays["Зал"]
        measure = hall["inputs"]["measures"][0]
        assert measure["action"] == "install"
        assert Decimal(measure["parameters"]["after_hours"]) == 1400
        line = hall["estimate"]["lines"][0]
        assert Decimal(line["effects"][0]["savings"]) == 1440
        base = next(phase for phase in line["scenarios"] if phase["name"] == "base")
        assert Decimal(base["annual_net_rub"]) > 0
        assert base["payback_months"] < line["cost"]["life_months"]
        assert relays["Подсобка"]["estimate"]["status"] == "missing"


def plan_data():
    return {
        "title": "Освещение зала",
        "assessment_month": "2026-08",
        "estimate": {
            "start_month": "2026-09",
            "tariffs": {
                "electricity": {"rate": {"kind": "linear", "unit_price": 8}},
            },
            "measures": [
                {
                    "catalog_id": "01",
                    "action": "install",
                    "target": "Зал",
                    "quantity": 10,
                    "reason": "Светильники проверены по освещённости",
                    "parameters": {"before_w": 72, "after_w": 36, "hours": 3000},
                    "budget": {
                        "equipment_rub": 1700,
                        "installation_rub": 800,
                        "annual_service_rub": 0,
                    },
                }
            ],
        },
    }


def api_write(client, url, json=None, *, version=None, key=None, method="POST"):
    headers = {"Idempotency-Key": key or str(uuid4())}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return client.request(method, url, headers=headers, json=json)


def test_plan_to_approved_work_and_post_installation_effect(engineering_app):
    app, uow, owner, engineer, _, branch, _, other = engineering_app
    before = uow.read_snapshot()
    electric = next(r for r in before.resource_types if r.analytic_kind.value == "electricity")
    receipts = []
    for offset in range(12):
        period = month_at("2025-12", offset)
        _, end = month_period_bounds_utc(period, branch.timezone)
        receipts.append(
            MonthlyReceiptRecord(
                uuid4(),
                1,
                end,
                end,
                None,
                branch.id,
                electric.id,
                period,
                Decimal(90 if offset >= 10 else 100),
                None,
            )
        )
    uow.write_initial_snapshot(
        replace(before, monthly_receipts=tuple(receipts)), allow_overwrite=True
    )
    endpoint = f"{ROOT}/branches/{branch.id}"
    with TestClient(app) as client:
        login(client, engineer)
        estimate = accepted(
            api_write(client, f"{endpoint}/estimate?month=2026-08", plan_data()["estimate"])
        )
        assert estimate["scenarios"][1]["payback_months"] == 35
        key = str(uuid4())
        payload = plan_data()
        created = accepted(api_write(client, f"{endpoint}/plans", payload, key=key), 201)
        assert accepted(api_write(client, f"{endpoint}/plans", payload, key=key), 201) == created
        url = f"{endpoint}/plans/{created['id']}"
        payload["title"] = "Модернизация освещения"
        edited = accepted(api_write(client, url, payload, version=created["version"], method="PUT"))
        assert (
            api_write(client, url, payload, version=created["version"], method="PUT").status_code
            == 412
        )
        assert (
            api_write(
                client,
                f"{ROOT}/branches/{other.id}/plans/{created['id']}/submit",
                version=edited["version"],
            ).status_code
            == 404
        )
        key = str(uuid4())
        submitted = accepted(api_write(client, f"{url}/submit", version=edited["version"], key=key))
        assert len(submitted["links"]) == 1
        assert (
            accepted(api_write(client, f"{url}/submit", version=edited["version"], key=key))
            == submitted
        )
        assert accepted(api_write(client, f"{url}/submit", version=edited["version"])) == submitted
        request = submitted["links"][0]["request"]
        request_url = f"/api/v1/service-requests/{request['id']}/actions"
        assert len(uow.read_snapshot().service_requests) == 1

        login(client, owner)
        mt = next(m for m in uow.read_snapshot().maintenance_types if m.active)
        request = accepted(
            api_write(
                client,
                request_url,
                {
                    "action": "accept",
                    "assigned_user_id": str(engineer.id),
                    "maintenance_type_id": str(mt.id),
                    "due_at": "2026-09-10T12:00:00Z",
                },
                version=request["version"],
            )
        )
        task = request["data"]["task_id"]
        login(client, engineer)
        request = accepted(
            api_write(client, request_url, {"action": "start"}, version=request["version"])
        )
        assert (
            api_write(
                client,
                request_url,
                {"action": "submit", "result": "Готово"},
                version=request["version"],
            ).status_code
            == 422
        )
        request = accepted(
            api_write(
                client,
                request_url,
                {
                    "action": "submit",
                    "result": "Заменили светильники",
                    "measurements": "Равная освещённость",
                    "commissioned_on": "2026-09-10",
                    "actual_cost_rub": 24800,
                },
                version=request["version"],
            )
        )
        login(client, owner)
        key = str(uuid4())
        completed = accepted(
            api_write(
                client, request_url, {"action": "finish"}, version=request["version"], key=key
            )
        )
        assert completed == accepted(
            api_write(
                client, request_url, {"action": "finish"}, version=request["version"], key=key
            )
        )
        restored = uow.read_snapshot()
        assert sum(str(t.id) == task for t in restored.maintenance_tasks) == 1
        assert sum(str(t.task_id) == task for t in restored.maintenance_logs) == 1
        assert any(
            str(eq.id) == completed["data"]["installed_equipment_id"] for eq in restored.equipment
        )
        effect = accepted(client.get(f"{url}/effect"))
        assert Decimal(effect["actual_cost_rub"]) == 24800
        assert effect["comparable_months"] == 2
        assert all(Decimal(item["saved_quantity"]) == 10 for item in effect["effects"])
        duplicate = accepted(api_write(client, f"{endpoint}/plans", payload), 201)
        assert (
            api_write(
                client,
                f"{endpoint}/plans/{duplicate['id']}/submit",
                version=duplicate["version"],
            ).status_code
            == 409
        )
    restarted = create_app(app.state.settings)
    restarted.state.clock = FixedClock(NOW)
    with TestClient(restarted) as client:
        login(client, engineer)
        saved = accepted(client.get(f"{endpoint}/plans"))
        assert (
            next(item for item in saved if item["id"] == created["id"])["links"][0]["request"][
                "version"
            ]
            == completed["version"]
        )


def test_closure_finance_capacity_and_missing_data(engineering_app):
    from app.domain.common import VisitorRecord

    app, uow, owner, engineer, _, branch, second, _ = engineering_app
    snapshot = uow.read_snapshot()
    receipts = []
    visitors = []
    for i in range(12):
        period = month_at("2025-12", i)
        _, end = month_period_bounds_utc(period, branch.timezone)
        for r in snapshot.resource_types:
            if r.analytic_kind.value in ("electricity", "heat", "water", "gas"):
                receipts.append(
                    MonthlyReceiptRecord(
                        uuid4(),
                        1,
                        end,
                        end,
                        None,
                        branch.id,
                        r.id,
                        period,
                        Decimal(10),
                        Decimal(100),
                    )
                )
        visitors.append(VisitorRecord(uuid4(), 1, end, end, None, branch.id, period, 1200))
    uow.write_initial_snapshot(
        replace(
            snapshot,
            monthly_receipts=tuple(receipts),
            visitor_statistics=tuple(
                v for v in snapshot.visitor_statistics if v.branch_id != branch.id
            )
            + tuple(visitors),
        ),
        allow_overwrite=True,
    )
    url = f"{ROOT}/branches/{branch.id}/closure-assessment"
    payload = {
        "month": "2026-11",
        "keep": {"capital_rub": 0, "annual_cost_rub": 1000000, "annual_contribution_rub": 350000},
        "improve": {
            "capital_rub": 80000,
            "annual_cost_rub": 900000,
            "annual_contribution_rub": 350000,
        },
        "relocate_unavailable_reason": "Варианты аренды проверены",
        "transfer": {
            "destination_id": str(second.id),
            "exit_rub": 10000,
            "move_rub": 20000,
            "lease_obligations_rub": 30000,
            "annual_remaining_cost_rub": 20000,
            "annual_destination_cost_rub": 100000,
            "annual_retained_contribution_rub": 310000,
            "conservative_extra_cost_rub": 40000,
            "monthly_capacity": 1500,
            "travel_minutes": 10,
            "max_travel_minutes": 20,
            "preserves_services": True,
            "accessible": True,
            "mandatory_presence": False,
        },
    }
    with TestClient(app) as client:
        login(client, owner)
        assert accepted(api_write(client, url, {"month": "2026-11"}))["status"] == "investigate"
        review = accepted(api_write(client, url, payload))
        assert review["full_months"] == 12 and review["status"] == "review_closure"
        blocked = {**payload, "transfer": {**payload["transfer"], "mandatory_presence": True}}
        assert accepted(api_write(client, url, blocked))["status"] == "blocked"
        blocked = {**payload, "transfer": {**payload["transfer"], "monthly_capacity": 500}}
        assert accepted(api_write(client, url, blocked))["status"] == "blocked"
        login(client, engineer)
        assert api_write(client, url, payload).status_code == 403
        assert (
            next(b for b in uow.read_snapshot().branches if b.id == branch.id).archived_at is None
        )


def test_gateway_and_request_scenario_with_background_timer(engineering_app, monkeypatch):
    from time import monotonic, sleep

    import app.main

    application, uow, _, engineer, _, branch, _, other = engineering_app
    monkeypatch.setattr(app.main, "TELEMETRY_TICK_SECONDS", 0.05)
    root = "/api/v1/telemetry"
    with TestClient(application) as ui, TestClient(application) as gateway:
        login(ui, engineer)
        assert ui.post(f"{root}/branches/{other.id}/demo-device").status_code == 404
        credential = accepted(ui.post(f"{root}/branches/{branch.id}/demo-device"), 201)
        packet = {
            "event_id": str(uuid4()),
            "external_id": credential["external_id"],
            "observed_at": (NOW - timedelta(seconds=1)).isoformat(),
            "mode": "heating",
            "active_codes": ["SIM_LOCKOUT"],
            "heat_requested": True,
            "burner_running": False,
            "supply_c": 0,
            "return_c": None,
        }
        assert gateway.post(f"{root}/events", json=packet).status_code == 403
        headers = {"Authorization": f"Bearer {credential['token']}"}
        assert (
            accepted(gateway.post(f"{root}/events", json=packet, headers=headers), 202)["replayed"]
            is False
        )
        assert (
            accepted(gateway.post(f"{root}/events", json=packet, headers=headers), 202)["replayed"]
            is True
        )
        old = {
            **packet,
            "event_id": str(uuid4()),
            "active_codes": [],
            "observed_at": (NOW - timedelta(minutes=5)).isoformat(),
        }
        assert gateway.post(f"{root}/events", json=old, headers=headers).status_code == 202
        notices = accepted(ui.get(f"{root}/notifications"))
        assert notices["total"] == 1
        notice = notices["items"][0]
        assert notice["severity"] == "critical" and notice["evidence"][0]["supply_c"] == 0
        assert notice["evidence"][0]["return_c"] is None
        notice_url = f"{root}/incidents/{notice['id']}"
        item = accepted(ui.post(f"{notice_url}/request"), 201)
        assert accepted(ui.post(f"{notice_url}/request"), 201) == item
        seen = accepted(ui.post(f"{notice_url}/read"))
        assert seen["read_at"] and not seen["recovered_at"]
        application.state.clock = FixedClock(NOW + timedelta(minutes=4))
        deadline = monotonic() + 3
        view = accepted(ui.get(f"{root}/branches/{branch.id}?month=2026-12"))
        while (
            not any(i["rule"] == "connection" for i in view["incidents"]) and monotonic() < deadline
        ):
            sleep(0.06)
            view = accepted(ui.get(f"{root}/branches/{branch.id}?month=2026-12"))
        assert {i["rule"] for i in view["incidents"]} == {"connection", "controller:SIM_LOCKOUT"}
        assert view["devices"][0]["link"] == "offline"
        still_fault = {
            **packet,
            "event_id": str(uuid4()),
            "observed_at": (NOW + timedelta(minutes=3, seconds=59)).isoformat(),
        }
        assert gateway.post(f"{root}/events", json=still_fault, headers=headers).status_code == 202
        view = accepted(ui.get(f"{root}/branches/{branch.id}?month=2026-12"))
        states = {incident["rule"]: incident["recovered_at"] for incident in view["incidents"]}
        assert states["connection"] and states["controller:SIM_LOCKOUT"] is None
        assert view["devices"][0]["link"] == "connected"
    with TestClient(create_app(application.state.settings)) as ui:
        login(ui, engineer)
        assert accepted(ui.post(f"{notice_url}/request"), 201)["id"] == item["id"]
    assert len(uow.read_snapshot().service_requests) == 1
