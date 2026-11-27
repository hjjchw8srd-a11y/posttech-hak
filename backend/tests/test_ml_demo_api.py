from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import heat_norm
import pytest
from fastapi.testclient import TestClient
from heat_features import table

from app.config import Settings
from app.domain.forecasts import source_uuid
from app.forecast_import import import_archive
from app.main import create_app
from app.services.forecasts import ForecastService
from app.services.heat_resource_adapter import HeatResourceAdapter
from app.storage.json_uow import JsonUnitOfWork

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/synthetic/data.zip"
ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    from app.seed.cli import execute_seed

    root = tmp_path_factory.mktemp("ml-http")
    native = root / "native"
    native.mkdir()
    normal_state = native / "demo-state.json"
    execute_seed(
        state_file=normal_state, seed=20261125,
        as_of=datetime(2026, 11, 25, 9, tzinfo=UTC), reset_demo=False, confirm=False,
    )
    staged = root / "source.json"
    missing = root / "missing.json"
    initial = import_archive(ARCHIVE, created_at=datetime(2026, 11, 27, tzinfo=UTC))
    uow = JsonUnitOfWork(staged)
    uow.write_initial_snapshot(initial)
    JsonUnitOfWork(missing).write_initial_snapshot(initial)
    service = ForecastService(uow, {"heat": HeatResourceAdapter(heat_norm.BUNDLE)})
    batch = service.refresh("heat").batch
    app = create_app(Settings(
        test_data_dir=native, ml_demo_mode=True,
        ml_demo_state_file=staged, ml_demo_bundle_dir=heat_norm.BUNDLE,
    ))
    return app, initial.ml_dataset, batch, staged, missing


def login(client, role, *, suffix=None):
    users = client.get("/api/v1/auth/demo-users").json()["items"]
    user = next(
        item for item in users if item["role_code"] == role
        and (suffix is None or item["display_name"].endswith(suffix))
    )
    response = client.post(
        "/api/v1/auth/demo-session", json={"user_id": user["id"]},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 200


def test_registry_auth_scope_and_read_only(demo):
    app, dataset, _, staged, _ = demo
    before = staged.read_bytes()
    url = "/api/v1/ml-demo/branches"
    outside_id = str(source_uuid(dataset.source_sha256, "branch", "OPS-1285"))
    with TestClient(app) as client:
        assert client.get(url).status_code == 401
        assert client.get("/api/v1/leaderboard/ml?month=2025-03").status_code == 401
        login(client, "admin")
        body = client.get(url, params={"limit": 100, "offset": 1900}).json()
        assert body["total"] == 2000 and len(body["items"]) == 100
        assert "2025-03" in body["months"] and len(body["regions"]) == 30
        record = body["items"][0]
        assert record["postal_code"] is None and record["timezone"] is None
        assert client.get(f"{url}/{record['id']}").json() == record
        assert client.get("/api/v1/branches").json()["total"] == 64
        assert client.get(f"/api/v1/branches/{record['id']}").status_code == 404
        assert client.post(url, json={}, headers={"Origin": ORIGIN}).status_code == 405
        assert client.patch(
            f"{url}/{record['id']}", json={}, headers={"Origin": ORIGIN},
        ).status_code == 405
    with TestClient(app) as regional:
        login(regional, "maintenance", suffix="02")
        allowed = regional.get(url, params={"limit": 100}).json()
        assert 0 < allowed["total"] < 2000
        assert [region["name"] for region in allowed["regions"]] == ["Ярославская область"]
        assert {item["region_name"] for item in allowed["items"]} == {"Ярославская область"}
        assert regional.get(f"{url}/{outside_id}").status_code == 404
        allowed_ids = {item["id"] for item in allowed["items"]}
        assert regional.get(
            f"/api/v1/branches/{outside_id}/resource-forecasts", params={"resource": "heat"},
        ).status_code == 404
        rank = regional.get("/api/v1/leaderboard/ml?month=2025-03").json()
        assert all(item["branch_id"] in allowed_ids for item in rank["items"])
    assert staged.read_bytes() == before


def test_forecasts_and_financial_metric_use_persisted_model(demo):
    app, dataset, batch, _, _ = demo
    branch_id = source_uuid(dataset.source_sha256, "branch", "OPS-1285")
    query = {"resource": "heat", "from": "2025-03-01", "to": "2025-04-01"}
    endpoint = f"/api/v1/branches/{branch_id}/resource-forecasts"
    with TestClient(app) as client:
        assert client.get(endpoint, params=query).status_code == 401
        login(client, "admin")
        body = client.get(endpoint, params=query).json()
        assert body["status"] == "available" and body["total"] == 1
        row = body["items"][0]
        source_record = next(
            value for value in batch.results
            if value.source_interval_id == row["source_interval_id"]
        )
        assert row["branch_id"] == str(source_record.branch_id)
        assert row["period_start"] == "2025-03-01" and row["period_end"] == "2025-04-01"
        assert row["model_version"] == batch.model_version
        amounts = ("actual", "forecast", "upper_bound", "excess", "tariff", "excess_cost")
        for field in amounts:
            assert Decimal(row[field]) == getattr(source_record, field)
        with ZipFile(ARCHIVE) as archive:
            features = heat_norm.periods(archive)[2]
            direct = heat_norm.score_bundle(
                features[features.interval_id.eq(row["source_interval_id"])],
            ).iloc[0]
        assert Decimal(row["forecast"]) == Decimal(str(direct.expected_gcal))
        assert Decimal(row["upper_bound"]) == Decimal(str(direct.q95_cal95))
        branch = client.get(f"/api/v1/ml-demo/branches/{branch_id}").json()
        assert row["meter_id"] == branch["meters"][0]["id"]
        assert row["resource_id"] == branch["meters"][0]["resource_id"]
        assert client.get(endpoint, params={"resource": "electricity"}).json()["status"] == (
            "unsupported"
        )
        assert client.get(endpoint, params=query | {"to": "2025-01-01"}).status_code == 422
        ranking = client.get(
            "/api/v1/leaderboard/ml", params={"month": "2025-03", "limit": 100},
        ).json()
        assert ranking["metric"] == "ml_excess_cost"
        assert ranking["status"] == "available"
        assert ranking["period_start"] == row["period_start"]
        assert ranking["resource_id"] == row["resource_id"]
        scores = [Decimal(item["score"]) for item in ranking["items"]]
        assert scores and scores == sorted(scores, reverse=True)
        available = {item.source_interval_id: item for item in batch.results}
        for item in ranking["items"]:
            sample = available[item["source_interval_id"]]
            assert sample.forecast_status == "available"
            assert sample.anomaly_status == "above_threshold"
            assert sample.excess_cost == Decimal(item["score"])
            assert sample.period_start.isoformat() == ranking["period_start"]
            assert sample.period_end.isoformat() == ranking["period_end"]


def test_missing_inapplicable_and_stale(demo, monkeypatch, tmp_path):
    app, dataset, _, _, missing = demo
    branch_id = source_uuid(dataset.source_sha256, "branch", "OPS-1285")
    endpoint = f"/api/v1/branches/{branch_id}/resource-forecasts"
    with TestClient(app) as client:
        login(client, "admin")
        params = {"resource": "heat"}
        absent_period = client.get(endpoint, params=params | {"from": "2026-01-01"}).json()
        assert absent_period["status"] == "missing" and absent_period["items"] == []
        with ZipFile(ARCHIVE) as archive:
            contracts = table(archive, "contracts")
            electric_only = contracts.loc[
                contracts.payment_scheme.eq("not_applicable_electric_only"), "branch_id"
            ].iloc[0]
        inapplicable_id = source_uuid(dataset.source_sha256, "branch", electric_only)
        resp = client.get(
            f"/api/v1/branches/{inapplicable_id}/resource-forecasts", params=params,
        ).json()
        assert resp["status"] == "not_applicable" and resp["items"] == []
        settings = app.state.settings
        for name in ("point.txt", "upper.txt", "model.json"):
            original = (heat_norm.BUNDLE / name).read_bytes()
            (tmp_path / name).write_bytes(original + (b"\n" if name == "model.json" else b""))
        with monkeypatch.context() as patch:
            patch.setattr(settings, "ml_demo_bundle_dir", tmp_path)
            stale = client.get(endpoint, params=params).json()
            assert stale["status"] == "stale" and stale["items"] == []
            ranking = client.get("/api/v1/leaderboard/ml?month=2025-03").json()
            assert ranking["status"] == "stale" and ranking["items"] == []
        with monkeypatch.context() as patch:
            patch.setattr(settings, "ml_demo_bundle_dir", tmp_path / "absent")
            assert client.get(endpoint, params=params).json()["status"] == "failed"
        with monkeypatch.context() as patch:
            patch.setattr(settings, "ml_demo_state_file", missing)
            assert client.get(endpoint, params=params).json()["status"] == "missing"
        with monkeypatch.context() as patch:
            patch.setattr(settings, "ml_demo_mode", False)
            assert client.get("/api/v1/ml-demo/branches").status_code == 404
            assert client.get("/api/v1/branches").json()["total"] == 64
