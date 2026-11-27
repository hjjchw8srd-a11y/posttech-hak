from csv import DictReader
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

import heat_norm
import pytest
from fastapi.testclient import TestClient
from heat_features import table
from openpyxl import load_workbook

from app.config import Settings
from app.domain.forecasts import source_uuid
from app.forecast_import import import_archive
from app.forecast_import.accounts import attach_demo_accounts
from app.main import create_app
from app.services.forecasts import ForecastService
from app.services.heat_resource_adapter import HeatResourceAdapter
from app.storage.json_uow import JsonUnitOfWork

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/synthetic/data.zip"
ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("primary-http")
    staged = root / "state.json"
    missing = root / "missing.json"
    initial = attach_demo_accounts(import_archive(
        ARCHIVE, created_at=datetime(2026, 11, 27, tzinfo=UTC),
    ))
    uow = JsonUnitOfWork(staged)
    uow.write_initial_snapshot(initial)
    service = ForecastService(uow, {"heat": HeatResourceAdapter(heat_norm.BUNDLE)})
    batch = service.refresh("heat").batch
    app = create_app(Settings(
        test_data_dir=root, state_file=staged, forecast_bundle_dir=heat_norm.BUNDLE,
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
    app, _, _, staged, _ = demo
    source_before = JsonUnitOfWork(staged).read_snapshot().ml_dataset
    url = "/api/v1/branches"
    with TestClient(app) as client:
        assert client.get(url).status_code == 401
        assert client.get("/api/v1/leaderboard/ml?month=2025-03").status_code == 401
        assert client.get("/api/v1/analytics/source-resource").status_code == 401
        login(client, "admin")
        body = client.get(url, params={"limit": 100, "offset": 1900}).json()
        assert body["total"] == 2000 and len(body["items"]) == 100
        assert "2025-03" in body["months"] and len(body["regions"]) == 30
        record = body["items"][0]
        assert record["postal_code"] is None and record["timezone"] is None
        assert client.get(f"{url}/{record['id']}").json() == record
        assert client.get("/api/v1/ml-demo/branches").status_code == 404
        outside_id = next(
            item["id"] for item in body["items"] if item["region_name"] != "Пермский край"
        )
        assert not JsonUnitOfWork(staged).read_snapshot().branches
        assert client.post(url, json={}, headers={"Origin": ORIGIN}).status_code == 403
        assert client.patch(
            f"{url}/{record['id']}", json={}, headers={"Origin": ORIGIN},
        ).status_code == 403
    with TestClient(app) as regional:
        login(regional, "maintenance")
        allowed = regional.get(url, params={"limit": 100}).json()
        assert 0 < allowed["total"] < 2000
        assert [region["name"] for region in allowed["regions"]] == ["Пермский край"]
        assert {item["region_name"] for item in allowed["items"]} == {"Пермский край"}
        assert regional.get(f"{url}/{outside_id}").status_code == 404
        allowed_ids = {item["id"] for item in allowed["items"]}
        assert regional.get(
            f"/api/v1/branches/{outside_id}/resource-forecasts", params={"resource": "heat"},
        ).status_code == 404
        rank = regional.get("/api/v1/leaderboard/ml?month=2025-03").json()
        assert all(item["branch_id"] in allowed_ids for item in rank["items"])
        opts = {"month": "2025-03"}
        analytics_url = "/api/v1/analytics/source-resource"
        analytics = regional.get(analytics_url, params=opts).json()
        assert analytics["branch_count"] == allowed["total"]
        assert analytics["items"]
        assert all(item["branch_id"] in allowed_ids for item in analytics["items"])
        outside = {"branch_id": outside_id}
        assert regional.get(analytics_url, params=opts | outside).status_code == 404
        territory = regional.get("/api/v1/leaderboard/peers/territories", params=opts | {
            "level": "region",
        }).json()
        assert [row["name"] for row in territory["items"]] == ["Пермский край"]
        assert territory["items"][0]["id"] == allowed["regions"][0]["id"]
        export = regional.get(f"{analytics_url}/export", params={"dataset": "branches"})
        assert export.status_code == 200
        exported = list(DictReader(StringIO(export.content.decode("utf-8-sig"))))
        assert len(exported) == allowed["total"]
        assert {row["Регион"] for row in exported} == {"Пермский край"}
    with TestClient(app) as employee:
        login(employee, "employee")
        assert employee.get(url).json()["total"] == 1
        territory = employee.get("/api/v1/leaderboard/peers/territories", params={
            "month": "2025-03", "level": "settlement",
        }).json()
        assert territory["items"] == []
    assert JsonUnitOfWork(staged).read_snapshot().ml_dataset == source_before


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
        branch = client.get(f"/api/v1/branches/{branch_id}").json()
        with ZipFile(ARCHIVE) as archive:
            source_branch = table(archive, "branches").set_index("branch_id").loc["OPS-1285"]
        assert branch["weather_automation"] == source_branch.weather_automation
        assert branch["build_year"] == int(source_branch.build_year)
        assert row["meter_id"] == branch["meters"][0]["id"]
        assert row["resource_id"] == branch["meters"][0]["resource_id"]
        source = client.get(f"/api/v1/branches/{branch_id}/source-data").json()
        assert any(r["meter_id"] == row["meter_id"] for r in source["readings"])
        assert any(t["variable_rate"] == row["tariff"] for t in source["tariffs"])
        summary = client.get("/api/v1/analytics/source-heat?month=2025-03").json()
        assert summary["status"] == "available" and summary["branch_count"] > 1
        peers = client.get("/api/v1/leaderboard/peers?month=2025-03").json()
        assert peers["status"] == "available" and peers["total"] > 0
        csv_response = client.get("/api/v1/leaderboard/ml.csv?month=2025-03")
        assert csv_response.status_code == 200 and "OPS-1285" in csv_response.text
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


def test_source_analytics_uses_observations_with_or_without_forecasts(demo):
    app, dataset, batch, _, _ = demo
    branch_id = str(source_uuid(dataset.source_sha256, "branch", "OPS-1285"))
    endpoint = "/api/v1/analytics/source-resource"
    filters = {"branch_id": branch_id, "month": "2025-03"}
    with TestClient(app) as client:
        login(client, "admin")
        analytics = client.get(endpoint, params=filters).json()
        assert analytics["status"] == analytics["forecast_status"] == "available"
        assert analytics["branch_count"] == analytics["total"] == 1
        row = analytics["items"][0]
        assert row["branch_id"] == branch_id
        assert row["period_start"] == "2025-03-01" and row["period_end"] == "2025-04-01"
        assert row["actual"] == "3.852" and row["cost"] == "9383.28"
        forecast = next(
            item for item in batch.results if item.source_interval_id == row["interval_id"]
        )
        assert Decimal(row["forecast"]) == forecast.forecast
        assert Decimal(row["upper_bound"]) == forecast.upper_bound
        assert row["excess_cost"] == "6207.97"
        assert analytics["anomaly_count"] == analytics["intensity_count"] == 1
        assert analytics["previous_year"]["matched_count"] == 1
        assert analytics["summary"] == analytics["dynamics"][-1]
        assert analytics["summary"]["known_cost"] == "9383.28"
        for view in ("anomalies", "recommendations"):
            filtered = client.get(endpoint, params=filters | {"view": view}).json()
            assert filtered["items"] == [row] and row["recommendation"]
        archived = client.get(endpoint, params=filters | {"month": "2024-03"}).json()
        assert archived["status"] == "available" and archived["forecast_status"] == "missing"
        assert archived["summary"]["actual"] == analytics["previous_year"]["baseline"]
        assert archived["summary"]["forecast"] is None and archived["anomaly_count"] is None
        assert archived["summary"]["paired_count"] == 0
        missing = client.get(endpoint, params=filters | {"month": "2026-03"}).json()
        assert missing["status"] == "missing" and missing["summary"]["actual"] is None
        for resource in ("electricity", "water", "gas"):
            absent = client.get(endpoint, params=filters | {"resource": resource}).json()
            assert absent["status"] == "resource_not_recorded"
            assert absent["forecast_status"] == "unsupported" and absent["items"] == []
            assert absent["summary"]["actual"] is None and absent["summary"]["known_cost"] is None
        csv_file = client.get(f"{endpoint}/export", params=filters)
        assert csv_file.status_code == 200
        exported = list(DictReader(StringIO(csv_file.content.decode("utf-8-sig"))))
        assert len(exported) == 1 and exported[0]["ОПС"] == "OPS-1285"
        xlsx_file = client.get(f"{endpoint}/export", params=filters | {"format": "xlsx"})
        assert xlsx_file.status_code == 200
        workbook = load_workbook(BytesIO(xlsx_file.content), read_only=True, data_only=True)
        assert list(workbook.active.values)[1][:4] == ("OPS-1285", "Пермь", 3.852, 9383.28)
        workbook.close()
        readings_file = client.get(f"{endpoint}/export", params=filters | {"dataset": "readings"})
        assert readings_file.status_code == 200
        readings = list(DictReader(StringIO(readings_file.content.decode("utf-8-sig"))))
        assert {row["ОПС"] for row in readings} == {"OPS-1285"}
        assert all(row["Дата"].startswith("2025-03-") for row in readings)
        peers_file = client.get(
            f"{endpoint}/export", params={"month": "2025-03", "dataset": "peers"},
        )
        assert peers_file.status_code == 200 and "К уровню аналогов" in peers_file.text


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
            patch.setattr(settings, "forecast_bundle_dir", tmp_path)
            stale = client.get(endpoint, params=params).json()
            assert stale["status"] == "stale" and stale["items"] == []
            ranking = client.get("/api/v1/leaderboard/ml?month=2025-03").json()
            assert ranking["status"] == "stale" and ranking["items"] == []
            assert client.get("/api/v1/leaderboard/ml.csv?month=2025-03").status_code == 404
            analytics = client.get("/api/v1/analytics/source-resource", params={
                "branch_id": str(branch_id), "month": "2025-03",
            }).json()
            assert analytics["forecast_status"] == "stale"
            assert analytics["summary"]["actual"] == "3.852"
            assert analytics["summary"]["forecast"] is None
        with monkeypatch.context() as patch:
            patch.setattr(settings, "forecast_bundle_dir", tmp_path / "absent")
            assert client.get(endpoint, params=params).json()["status"] == "failed"
        current = JsonUnitOfWork(settings.state_file).read_snapshot()
        JsonUnitOfWork(missing).write_initial_snapshot(replace(current, forecast_batches=()))
        with monkeypatch.context() as patch:
            patch.setattr(settings, "state_file", missing)
            assert client.get(endpoint, params=params).json()["status"] == "missing"
