import argparse
import json
import time
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.access_scope import build_access_scope
from app.domain.calculations import build_consumption_report
from app.domain.common import RoleCode
from app.storage.demo_import import import_plan
from app.storage.postgres_uow import PostgresUnitOfWork


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    settings = Settings(_env_file=args.env_file, zont_scheduler_enabled=False)
    root = Path("outputs/postgres-import-2.1")
    planned = json.loads((root / "plan.json").read_bytes())
    target = planned["selection"]["main_ops_id"]
    started = time.monotonic()
    from app import main as application

    app = (
        application.app
        if args.env_file.resolve() == Path(".env").resolve()
        else application.create_app(settings)
    )
    app.state.settings.zont_scheduler_enabled = False
    result = {"startup_seconds": round(time.monotonic() - started, 3), "checks": []}
    print(
        f"Загружен снимок PostgreSQL за {result['startup_seconds']} с; начинаются проверки API.",
        flush=True,
    )
    snapshot = app.state.uow.read_snapshot()
    assert len(snapshot.branches) == 4019 and len(snapshot.meter_readings) == 488918
    assert snapshot.is_demo
    legacy_ids = {
        row["id"]
        for row in json.loads((root / "zont-source/demo-state.json").read_bytes())["collections"][
            "branches"
        ]
    }
    assert not legacy_ids.intersection(str(row.id) for row in snapshot.branches)
    credentials = json.loads(Path("outputs/zont-demo/credentials.json").read_bytes())
    origin = {"Origin": settings.frontend_origin}
    with TestClient(app) as client:
        assert client.get("/api/v1/health").json() == {"status": "ok", "is_demo": True}
        for role in ["engineer", "employee", "network_owner"]:
            account = next(row for row in credentials if row["role"] == role)
            response = client.post(
                "/api/v1/auth/session",
                json={"login": account["login"], "password": account["password"]},
                headers=origin,
            )
            assert response.status_code == 200, response.status_code
            started = time.monotonic()
            response = client.get("/api/v1/monitoring")
            assert response.status_code == 200, response.status_code
            overview = response.json()
            assert len(overview["devices"]) == 2
            assert {row["postal_code"] for row in overview["devices"]} == {"900133"}
            if role == "engineer":
                summary = client.get(
                    "/api/v1/engineering/branches",
                    params={"q": "Санкт-Петербург", "limit": 50},
                )
                assert summary.status_code == 200 and summary.json()["total"] == 5
                other = next(
                    row
                    for row in snapshot.branches
                    if str(row.id) not in {item["ops_id"] for item in planned["selection"]["sites"]}
                )
                assert client.get(f"/api/v1/branches/{other.id}").status_code in {
                    403,
                    404,
                }
            if role == "network_owner":
                summary = client.get(
                    "/api/v1/engineering/branches", params={"q": "900133", "limit": 50}
                )
                assert summary.status_code == 200 and summary.json()["total"] == 1
            history = client.get(
                f"/api/v1/monitoring/devices/{overview['devices'][0]['id']}",
                params={"days": 30},
            )
            assert history.status_code == 200 and history.json()["readings"]
            notices = client.get("/api/v1/monitoring/incidents")
            assert notices.status_code == 200
            for incident in notices.json()["items"]:
                if incident.get("request_id"):
                    request = client.get(f"/api/v1/service-requests/{incident['request_id']}")
                    if role == "employee":
                        assert request.status_code == 403
                    else:
                        assert request.status_code == 200
                        assert request.json()["branch_id"] == target
            result["checks"].append(
                {
                    "role": role,
                    "monitoring_seconds": round(time.monotonic() - started, 3),
                    "devices": len(overview["devices"]),
                    "history_rows": len(history.json()["readings"]),
                }
            )
            print(f"API и прежний пароль роли {role}: OK", flush=True)
        data = client.get(f"/api/v1/branches/{target}/dataset", params={"month": "2025-12"})
        assert data.status_code == 200 and data.json()["items"]
        assert data.json()["branch_code"] == "OPS-0133"
        assert any(row["resource"] == "personnel" for row in data.json()["items"])
    base = app.state.uow.dataset_base
    view = base.branch_view(UUID(target))
    owner = next(row for row in snapshot.users if row.role_code == RoleCode.NETWORK_OWNER)
    report = build_consumption_report(
        snapshot,
        build_access_scope(owner, snapshot),
        month="2025-12",
        branch_id=UUID(target),
    )
    for row in report.rows:
        expected = view["months"]["2025-12"].get(row.analytic_kind.value)
        if expected:
            assert row.quantity == Decimal(expected["actual"])
            assert row.cost_rub == Decimal(expected["cost_rub"])
    result["dataset_monthly_values"] = "matched_source"
    uow = app.state.uow
    assert not any(uow.check_links().values())
    with psycopg.connect(settings.ops_database_dsn.get_secret_value()) as db:

        def count(table):
            return db.execute(
                psycopg.sql.SQL("SELECT count(*) FROM ops.{}").format(psycopg.sql.Identifier(table))
            ).fetchone()[0]

        tables = [
            "branches",
            "meter_readings",
            "devices",
            "incidents",
            "service_requests",
            "maintenance_tasks",
            "dataset_monthly_values",
            "import_entity_mappings",
        ]
        before = {name: count(name) for name in tables}
    repeated = import_plan(
        settings,
        root / "demo-state.json",
        root / "dataset-2.1.zip",
        root / "zont-source/demo-state.json",
        root / "repeat-backups",
    )
    assert repeated["status"] == "already_imported"
    with psycopg.connect(settings.ops_database_dsn.get_secret_value()) as db:
        for name, expected in before.items():
            assert (
                db.execute(
                    psycopg.sql.SQL("SELECT count(*) FROM ops.{}").format(
                        psycopg.sql.Identifier(name)
                    )
                ).fetchone()[0]
                == expected
            )
    result["counts"] = before
    result["repeat_import"] = "unchanged"
    started = time.monotonic()
    restarted = PostgresUnitOfWork(
        settings.auth_database_dsn.get_secret_value(),
        settings.ops_database_dsn.get_secret_value(),
        allow_demo=True,
    )
    assert len(restarted.read_snapshot().branches) == 4019
    result["restart_seconds"] = round(time.monotonic() - started, 3)
    result["consistency"] = restarted.check_links()
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "verified",
                "counts": before,
                "startup_seconds": result["startup_seconds"],
                "restart_seconds": result["restart_seconds"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
