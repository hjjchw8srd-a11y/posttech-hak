from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.forecast_import import import_archive
from app.forecast_import.accounts import attach_demo_accounts
from app.main import create_app
from app.services.forecasts import ForecastService
from app.services.heat_v2_adapter import DEFAULT_V2_BUNDLE, HeatV2Adapter
from app.storage.json_uow import JsonUnitOfWork

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture(scope="module")
def v2_app(tmp_path_factory):
    root = tmp_path_factory.mktemp("dataset-v2")
    state = root / "state.json"
    snapshot = attach_demo_accounts(
        import_archive(
            ROOT / "data/synthetic/energy_v2/heat-operations-v2.zip",
            created_at=datetime(2026, 11, 28, tzinfo=UTC),
        )
    )
    uow = JsonUnitOfWork(state)
    uow.write_initial_snapshot(snapshot)
    ForecastService(uow, {"heat": HeatV2Adapter(DEFAULT_V2_BUNDLE)}).refresh("heat")
    app = create_app(
        Settings(test_data_dir=root, state_file=state, forecast_bundle_dir=DEFAULT_V2_BUNDLE)
    )
    return app, uow


def sign_in(client, role):
    users = client.get("/api/v1/auth/demo-users").json()["items"]
    user = next(row for row in users if row["role_code"] == role)
    response = client.post(
        "/api/v1/auth/demo-session", json={"user_id": user["id"]}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 200


def test_v2_registry_passport_forecasts_and_scope(v2_app):
    app, uow = v2_app
    with TestClient(app) as client:
        assert client.get("/api/v1/branches").status_code == 401
        sign_in(client, "manager")
        registry = client.get("/api/v1/branches", params={"limit": 100}).json()
        assert registry["total"] == 2000
        warehouse = next(row for row in registry["items"] if row["object_type"] == "warehouse")
        detail = client.get("/api/v1/branches/" + warehouse["id"]).json()
        assert detail["dataset_version"] == "energy_v2"
        assert float(detail["energy_attributes"]["heated_volume_m3"]) > 0
        response = client.get(
            "/api/v1/branches/" + warehouse["id"] + "/resource-forecasts",
            params={"resource": "heat", "from": "2025-01-01", "to": "2026-01-01", "limit": 100},
        )
        assert response.status_code == 200
        assert response.json()["items"]
        assert any(row["method_used"] for row in response.json()["items"])
        analytics = client.get(
            "/api/v1/analytics/source-resource", params={"month": "2025-02", "resource": "heat"}
        )
        assert analytics.status_code == 200
    reread = (
        JsonUnitOfWork(uow.state_file).read_snapshot()
        if hasattr(uow, "state_file")
        else uow.read_snapshot()
    )
    assert reread.ml_dataset is not None
    available = [
        r
        for batch in reread.forecast_batches
        for r in batch.results
        if r.forecast_status == "available"
    ]
    assert available and all(
        r.method_used in {"history_norm", "passport_weather_cold_start"} for r in available
    )
    assert any(r.fallback_reason == "no_branch_history" for r in available)
    assert any(r.comfort_status == "below_target" for r in available)
    with TestClient(app) as employee:
        sign_in(employee, "employee")
        own = employee.get("/api/v1/branches", params={"limit": 100}).json()
        assert own["total"] == 1
        outside = next(row["id"] for row in registry["items"] if row["id"] != own["items"][0]["id"])
        assert employee.get("/api/v1/branches/" + outside).status_code == 404


def test_v1_quality_without_episode_remains_available():
    from app.services.source_heat_operations import case_dto

    row = {
        "episode_id": float("nan"),
        "contract_id": "CTR-TEST",
        "counterparty": "Демо",
        "period_start": "2025-02-01",
        "period_end": "2025-03-01",
        "confirmed_hours": float("nan"),
        "claim_rub": float("nan"),
        "received_rub": 0,
        "observation_count": 0,
        "status": "needs_measurements",
    }
    result = case_dto(row, {}, {})
    assert result.episode_id is None
    assert result.claim_rub is None
