from datetime import datetime
from types import SimpleNamespace

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.config import Settings
from app.domain.common import RoleCode
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.storage.json_uow import JsonUnitOfWork

ORIGIN = {"Origin": "http://127.0.0.1:5173"}


def test_water_receipt_compares_historical_month_and_reports_missing_inputs(
    test_settings: Settings, monkeypatch: MonkeyPatch,
) -> None:
    clock = SimpleNamespace(now=lambda: datetime.fromisoformat("2026-11-29T12:00:00Z"))
    assert test_settings.state_file is not None
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    JsonUnitOfWork(test_settings.state_file, clock=clock).write_initial_snapshot(snapshot)
    app = create_app(test_settings)
    app.state.clock = clock
    resource = next(item for item in snapshot.resource_types if item.code == "water")
    employee = next(item for item in snapshot.users if item.role_code == RoleCode.EMPLOYEE)
    base = f"/api/v1/branches/{employee.primary_branch_id}"
    archive = {"months": {"2026-09": {"water": {"forecast": "22.5"}}}}
    monkeypatch.setattr(JsonUnitOfWork, "dataset_base", property(
        lambda _: SimpleNamespace(branch_view=lambda _: archive),
    ))

    with TestClient(app) as client:
        assert client.post(
            "/api/v1/auth/demo-session", headers=ORIGIN, json={"user_id": str(employee.id)},
        ).status_code == 200
        comparison = f"{base}/receipt-expectation?resource_type_id={resource.id}"
        for month, actual in (("2026-09", "30"), ("2026-10", "18")):
            saved = client.put(
                f"{base}/receipts/{resource.id}", headers=ORIGIN, params={"month": month},
                json={"quantity": actual},
            )
            assert saved.status_code == 200, saved.text
        september = client.get(f"{comparison}&month=2026-09").json()
        assert (september["month"], september["quantity"], september["actual_quantity"]) == (
            "2026-09", "22.5", "30",
        )
        assert september["deviation_quantity"] == "7.5"
        assert september["source"] == "dataset_forecast"

        october = client.get(f"{comparison}&month=2026-10").json()
        assert october["actual_quantity"] == "18"
        assert october["deviation_quantity"] is None
        assert october["reason"] == "features_unavailable"


def test_receipt_confirmation_is_scoped_versioned_and_durable(test_settings: Settings) -> None:
    clock = type("Clock", (), {"now": lambda _: datetime.fromisoformat("2026-11-29T12:00:00Z")})()
    assert test_settings.state_file is not None
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    uow = JsonUnitOfWork(test_settings.state_file, clock=clock)
    uow.write_initial_snapshot(snapshot)
    app = create_app(test_settings)
    app.state.clock = clock
    employee = next(u for u in snapshot.users if u.role_code == RoleCode.EMPLOYEE)
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    foreign = next(b for b in snapshot.branches if b.id != employee.primary_branch_id)
    resource = next(r for r in snapshot.resource_types if r.code == "electricity")
    base = f"/api/v1/branches/{employee.primary_branch_id}"
    put = f"{base}/receipts/{resource.id}?month=2026-11"
    forecast = f"{base}/receipt-forecast?resource_type_id={resource.id}"
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/demo-session", headers=ORIGIN, json={"user_id": str(employee.id)},
        )
        assert login.status_code == 200, login.text
        forbidden = client.put(
            f"/api/v1/branches/{foreign.id}/receipts/{resource.id}?month=2026-11",
            headers=ORIGIN, json={"cost_rub": "100.00"},
        )
        assert forbidden.status_code == 404
        assert client.put(put, headers=ORIGIN, json={}).status_code == 422
        response = client.put(put, headers=ORIGIN, json={"cost_rub": "100.25"})
        assert response.status_code == 200, response.text
        assert response.json()["quantity"] is None
        duplicate = client.put(put, headers=ORIGIN, json={"cost_rub": "100.25"})
        assert duplicate.json()["version"] == 1
        assert len(uow.read_snapshot().monthly_receipts) == 1
        open_forecast = client.get(f"{forecast}&month=2026-11").json()
        assert (open_forecast["month"], open_forecast["reason"]) == ("2026-12", "month_open")

        assert client.put(put, headers=ORIGIN, json={"quantity": "0"}).status_code == 412
        corrected = client.put(
            put, headers=ORIGIN, json={"quantity": "0", "cost_rub": "0", "expected_version": 1},
        )
        assert corrected.status_code == 200, corrected.text
        assert corrected.json()["quantity"] == "0"
        assert corrected.json()["version"] == 2

        saved = client.put(
            f"{base}/receipts/{resource.id}?month=2026-10", headers=ORIGIN,
            json={"cost_rub": "100.25"},
        )
        assert saved.status_code == 200, saved.text
        unavailable = client.get(f"{forecast}&month=2026-10").json()
        assert unavailable["reason"] == "receipt_quantity_required"

        assert client.post(
            "/api/v1/auth/demo-session", headers=ORIGIN, json={"user_id": str(owner.id)},
        ).status_code == 200
        assert client.put(put, headers=ORIGIN, json={"quantity": "0"}).status_code == 403

    restarted = create_app(test_settings)
    restarted.state.clock = clock
    with TestClient(restarted) as client:
        assert client.post(
            "/api/v1/auth/demo-session", headers=ORIGIN, json={"user_id": str(employee.id)},
        ).status_code == 200
        result = client.get(f"{base}/receipts?month=2026-11")
        assert result.json() == [corrected.json()]
