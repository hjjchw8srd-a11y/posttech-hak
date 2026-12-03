import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.access_scope import build_access_scope
from app.domain.clock import FixedClock
from app.domain.common import (
    ConflictError,
    NetworkRecord,
    ReadingSource,
    RoleCode,
    StorageBusyError,
    freeze_mapping,
)
from app.main import create_app
from app.schemas.telemetry import BoilerEvent, GatewayRegistration
from app.schemas.zont import Observation, TelemetryBatch
from app.seed.demo_users import DEMO_ACCOUNTS, DEMO_PASSWORD, ensure_demo_engineer
from app.seed.generator import build_seed_snapshot
from app.services.auth import internal_user_scope
from app.services.passwords import hash_password
from app.services.zont_monitoring import MonitoringService
from app.storage.codec import encode_snapshot_bytes, snapshot_to_dict
from app.storage.postgres_cli import digest, import_source, inspect_source
from app.storage.postgres_telemetry import PostgresTelemetryStore
from app.storage.postgres_uow import PostgresUnitOfWork
from app.storage.relational import migrate_database

pytestmark = [pytest.mark.integration, pytest.mark.storage]
ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
PASSWORD = "Existing test password 2026"


@pytest.fixture
def pg_settings(tmp_path):
    pg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    config = dotenv_values(ROOT / ".env.postgres.local")
    admin = os.environ.get("TEST_POSTGRES_ADMIN_DSN") or config.get("POSTGRES_ADMIN_DSN")
    if not admin:
        pytest.skip("Set TEST_POSTGRES_ADMIN_DSN for an isolated PostgreSQL server")
    suffix = uuid4().hex[:12]
    names = [f"postcode_test_auth_{suffix}", f"postcode_test_ops_{suffix}"]
    with pg.connect(admin, autocommit=True) as db:
        for name in names:
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    settings = Settings(
        _env_file=None,
        storage_backend="postgres",
        demo_mode=False,
        zont_mode="real",
        zont_scheduler_enabled=False,
        data_dir=tmp_path,
        state_file=tmp_path / "unused.json",
        auth_database_dsn=make_conninfo(admin, dbname=names[0]),
        ops_database_dsn=make_conninfo(admin, dbname=names[1]),
    )
    try:
        migrate_database(settings.auth_database_dsn.get_secret_value(), "auth")
        migrate_database(settings.ops_database_dsn.get_secret_value(), "ops")
        yield settings
    finally:
        with pg.connect(admin, autocommit=True) as db:
            for name in names:
                db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def runtime(settings, **kwargs):
    return PostgresUnitOfWork(
        settings.auth_database_dsn.get_secret_value(),
        settings.ops_database_dsn.get_secret_value(),
        clock=FixedClock(NOW),
        **kwargs,
    )


def fixture_snapshot():
    snapshot, _ = build_seed_snapshot(as_of=NOW)
    owner = next(user for user in snapshot.users if user.role_code == RoleCode.NETWORK_OWNER)
    owner = replace(owner, login="existing-owner", password_hash=hash_password(PASSWORD))
    foreign_network = NetworkRecord(uuid4(), "Other integration network")
    foreign_branch = replace(
        snapshot.branches[-1],
        id=uuid4(),
        network_id=foreign_network.id,
        responsible_user_ids=(),
        photo_ids=(),
        postal_code="999998",
    )
    return replace(
        snapshot,
        is_demo=False,
        users=tuple(owner if user.id == owner.id else user for user in snapshot.users),
        networks=(*snapshot.networks, foreign_network),
        branches=(*snapshot.branches, foreign_branch),
        meter_readings=tuple(
            replace(row, source=ReadingSource.IMPORT) for row in snapshot.meter_readings
        ),
    ), owner


def login(client, login_name="existing-owner", password=PASSWORD):
    return client.post(
        "/api/v1/auth/session", json={"login": login_name, "password": password}, headers=ORIGIN
    )


def body(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_old_password_change_assignments_and_restart(pg_settings):
    import psycopg

    snapshot, owner = fixture_snapshot()
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)
    assert uow.read_snapshot().users[0].id == snapshot.users[0].id
    branches = [row for row in snapshot.branches if row.network_id == owner.network_id][:2]
    foreign = next(row for row in snapshot.branches if row.network_id != owner.network_id)
    app = create_app(pg_settings)
    app.state.clock = FixedClock(NOW)
    app.state.uow = uow
    with TestClient(app) as client:
        body(login(client, " EXISTING-OWNER "))
        new_password = "Changed test password 2026"
        body(
            client.put(
                "/api/v1/auth/password",
                headers=ORIGIN,
                json={"current_password": PASSWORD, "new_password": new_password},
            )
        )
        assert login(client).status_code == 401
        body(login(client, password=new_password))
        payload = {
            "display_name": "Engineer integration",
            "role_code": "engineer",
            "login": "integration-engineer",
            "temporary_password": "Engineer password 2026",
            "branch_ids": [str(row.id) for row in branches],
            "region_ids": [],
            "active": True,
        }
        key = str(uuid4())
        engineer = body(
            client.post("/api/v1/users", json=payload, headers={**ORIGIN, "Idempotency-Key": key}),
            201,
        )
        body(
            client.post("/api/v1/users", json=payload, headers={**ORIGIN, "Idempotency-Key": key}),
            201,
        )
        changed = body(
            client.patch(
                f"/api/v1/users/{engineer['id']}",
                json={"branch_ids": [str(branches[1].id)]},
                headers={**ORIGIN, "If-Match": f'"{engineer["version"]}"'},
            )
        )
        assert changed["id"] == engineer["id"]
        body(login(client, "integration-engineer", "Engineer password 2026"))
        body(
            client.put(
                "/api/v1/auth/password",
                headers=ORIGIN,
                json={
                    "current_password": "Engineer password 2026",
                    "new_password": "Engineer changed password 2026",
                },
            )
        )
        assert client.get(f"/api/v1/branches/{branches[0].id}").status_code in (403, 404)
        assert client.get(f"/api/v1/branches/{foreign.id}").status_code in (403, 404)
        body(client.get(f"/api/v1/branches/{branches[1].id}"))
    with TestClient(create_app(pg_settings)) as client:
        body(login(client, "integration-engineer", "Engineer changed password 2026"))
        body(client.get(f"/api/v1/branches/{branches[1].id}"))
    with psycopg.connect(pg_settings.ops_database_dsn.get_secret_value()) as db:
        rows = db.execute(
            "SELECT ops_id,revoked_at,assigned_by_employee_id FROM ops.assignments "
            "WHERE assigned_to_employee_id=%s",
            (engineer["id"],),
        ).fetchall()
        assert len(rows) == 2 and sum(row[1] is None for row in rows) == 1
        assert all(row[2] == owner.id for row in rows)
        assert (
            db.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema='ops' "
                "AND column_name IN ('login','password_hash')"
            ).fetchone()[0]
            == 0
        )
    assert uow.check_links() == {
        "accounts_without_profile": 0,
        "profiles_without_credentials": 0,
        "duplicate_bindings": 0,
    }
    assert not pg_settings.state_file.exists()


def test_failed_profile_commit_retry_and_password_version(pg_settings):
    snapshot, owner = fixture_snapshot()
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)

    def fail():
        raise RuntimeError("Injected operations commit failure")

    failing = runtime(pg_settings, before_ops_commit=fail)
    candidate = replace(
        owner,
        id=uuid4(),
        login="retry-account",
        role_code=RoleCode.ENGINEER,
        branch_ids=(snapshot.branches[0].id,),
        region_ids=(),
    )
    scope = build_access_scope(owner, snapshot)
    with pytest.raises(RuntimeError, match="Injected"), failing.transaction() as tx:
        tx.users.add(candidate, scope)
        tx.commit()
    assert uow.check_links()["accounts_without_profile"] == 1
    assert not any(user.login == candidate.login for user in uow.read_snapshot().users)
    with uow.transaction() as tx:
        tx.users.add(candidate, scope)
        tx.commit()
    assert uow.check_links()["accounts_without_profile"] == 0
    old_hash = next(user for user in uow.read_snapshot().users if user.id == owner.id).password_hash
    with pytest.raises(RuntimeError, match="Injected"), failing.transaction() as tx:
        current = next(user for user in tx.snapshot().users if user.id == owner.id)
        tx.users.update(
            replace(current, password_hash=hash_password("Uncommitted password 2026")),
            scope,
            expected_version=current.version,
        )
        tx.commit()
    current = next(user for user in uow.read_snapshot().users if user.id == owner.id)
    assert current.password_hash == old_hash


def test_zont_sync_incident_request_history_dedup(pg_settings):
    import psycopg

    snapshot, owner = fixture_snapshot()
    branch = next(row for row in snapshot.branches if row.network_id == owner.network_id)
    engineer = replace(
        owner,
        id=uuid4(),
        login=None,
        password_hash=None,
        role_code=RoleCode.ENGINEER,
        branch_ids=(branch.id,),
        region_ids=(),
    )
    snapshot = replace(snapshot, users=(*snapshot.users, engineer))
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)
    pg_settings.zont_network_id = str(owner.network_id)
    equipment = next(row for row in snapshot.equipment if row.branch_id == branch.id)
    store = PostgresTelemetryStore(pg_settings.ops_database_dsn.get_secret_value())
    registered = store.register(
        branch.id, GatewayRegistration(equipment_id=equipment.id, external_id="zont:91001"), NOW
    )
    with store.connection(write=True) as db:
        db.execute(
            "INSERT INTO monitor_devices(device_id,remote_id,source,rules,capabilities) "
            "VALUES(?,?,'zont',?,'[]')",
            (str(registered.id), "91001", "{}"),
        )

    class Adapter:
        def devices(self):
            return [{"id": 91001}]

        def fetch_raw(self, device, since, now, raw):
            return TelemetryBatch(
                readings=[
                    Observation(at=NOW - timedelta(minutes=1), metric="boiler_error", value=1),
                    Observation(
                        at=NOW,
                        metric="room_c",
                        channel="sensor-1",
                        value=None,
                        quality="missing",
                        unit="°C",
                    ),
                ]
            )

    service = MonitoringService(pg_settings, uow, FixedClock(NOW), provider=Adapter())
    service.run()
    service.run()
    snapshot = uow.read_snapshot()
    requests = [row for row in snapshot.service_requests if row.data.get("telemetry_incident_id")]
    assert len(requests) == 1
    request = requests[0]
    assert request.branch_id == branch.id and request.data["assigned_user_id"] == str(engineer.id)
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM monitor_readings").fetchone()[0] == 2
        assert (
            db.execute(
                "SELECT count(*) FROM incidents WHERE recovered IS NULL AND severity='critical'"
            ).fetchone()[0]
            == 1
        )
        assert (
            db.execute("SELECT value FROM monitor_readings WHERE metric='room_c'").fetchone()[0]
            is None
        )
    app = create_app(pg_settings)
    app.state.clock = FixedClock(NOW)
    with TestClient(app) as client:
        body(login(client))
        view = body(client.get(f"/api/v1/monitoring/devices/{registered.id}?days=1"))
        assert view["readings"]
        body(client.get(f"/api/v1/service-requests/{request.id}"))
        assert body(client.get("/api/v1/monitoring/incidents"))["total"] >= 1
    with uow.transaction() as tx:
        current = next(row for row in tx.snapshot().service_requests if row.id == request.id)
        tx.service_requests.update(
            replace(
                current, data=freeze_mapping(dict(current.data) | {"work_status": "completed"})
            ),
            build_access_scope(owner, tx.snapshot()),
            expected_version=current.version,
        )
        tx.commit()
    with store.connection() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM incidents WHERE recovered IS NULL AND severity='critical'"
            ).fetchone()[0]
            == 1
        )
    with psycopg.connect(pg_settings.ops_database_dsn.get_secret_value()) as db:
        assert db.execute("SELECT count(*) FROM ops.telemetry_readings").fetchone()[0] == 2
        assert (
            db.execute(
                "SELECT count(*) FROM ops.request_events WHERE request_id=%s", (request.id,)
            ).fetchone()[0]
            > 0
        )


def test_gateway_persistence_and_replay(pg_settings):
    snapshot, _ = fixture_snapshot()
    runtime(pg_settings).import_snapshot(snapshot)
    equipment = snapshot.equipment[0]
    store = PostgresTelemetryStore(pg_settings.ops_database_dsn.get_secret_value())
    registered = store.register(
        equipment.branch_id,
        GatewayRegistration(equipment_id=equipment.id, external_id="gateway-test"),
        NOW,
    )
    event = BoilerEvent(event_id=uuid4(), external_id="gateway-test", observed_at=NOW, supply_c=44)
    assert not store.ingest(registered.token, event, NOW).replayed
    assert store.ingest(registered.token, event, NOW).replayed
    store.tick(NOW)
    restarted = PostgresTelemetryStore(pg_settings.ops_database_dsn.get_secret_value())
    with restarted.connection() as db:
        assert db.execute("SELECT count(*) FROM samples").fetchone()[0] == 1
        assert (
            db.execute("SELECT value FROM gateway_readings WHERE metric='supply_c'").fetchone()[0]
            == 44
        )
    with pytest.raises(ConflictError):
        restarted.register(
            equipment.branch_id,
            GatewayRegistration(equipment_id=equipment.id, external_id="demo-zont:1"),
            NOW,
        )


def test_migration_dry_run_repeat_and_exclusion(pg_settings, tmp_path):
    snapshot, _ = fixture_snapshot()
    source = tmp_path / "production-export.json"
    source.write_bytes(encode_snapshot_bytes(snapshot))
    exported = snapshot_to_dict(snapshot)
    manifest = {
        "source_sha256": digest(source),
        "provenance": {"kind": "production", "evidence": "isolated integration fixture"},
        "collections": {
            name: [row["id"] for row in rows] for name, rows in exported["collections"].items()
        },
    }
    proof = tmp_path / "provenance.json"
    proof.write_text(json.dumps(manifest), encoding="utf-8")
    uow = runtime(pg_settings)
    rows, selected = inspect_source(source, manifest)
    assert sum(row["eligible"] for row in rows) > 0 and not uow.read_snapshot().users
    first, status = import_source(uow, source, proof, tmp_path / "backups")
    assert status == "imported"
    count = len(uow.read_snapshot().meter_readings)
    _second, status = import_source(uow, source, proof, tmp_path / "second-backup")
    assert status == "already_imported" and len(uow.read_snapshot().meter_readings) == count
    assert sum(row["transferred"] for row in first) == sum(row["eligible"] for row in rows)
    assert uow.check_links()["accounts_without_profile"] == 0
    demo = tmp_path / "demo.json"
    demo.write_bytes(encode_snapshot_bytes(replace(snapshot, is_demo=True)))
    excluded, selected = inspect_source(demo, manifest)
    assert selected is None and all(row["excluded"] == row["found"] for row in excluded)


def test_no_fallback_and_schema_rollback(pg_settings):
    import psycopg
    from psycopg.conninfo import make_conninfo

    bad = make_conninfo(pg_settings.ops_database_dsn.get_secret_value(), port=1)
    with pytest.raises(StorageBusyError):
        PostgresUnitOfWork(pg_settings.auth_database_dsn.get_secret_value(), bad).read_snapshot()
    for kind, secret in (
        ("auth", pg_settings.auth_database_dsn),
        ("ops", pg_settings.ops_database_dsn),
    ):
        with psycopg.connect(secret.get_secret_value()) as db:
            for path in sorted(
                (ROOT / f"backend/app/storage/migrations/{kind}").glob("*.down.sql"), reverse=True
            ):
                db.execute(path.read_text(encoding="utf-8"))
        migrate_database(secret.get_secret_value(), kind)
    assert not runtime(pg_settings).read_snapshot().users
    assert not pg_settings.state_file.exists()


def test_historical_telemetry_import_excludes_demo_derivatives(pg_settings, tmp_path):
    from app.storage.json_uow import JsonUnitOfWork
    from app.storage.postgres_cli import plan_source

    snapshot, owner = fixture_snapshot()
    branch = next(row for row in snapshot.branches if row.network_id == owner.network_id)
    engineer = replace(
        owner,
        id=uuid4(),
        login=None,
        password_hash=None,
        role_code=RoleCode.ENGINEER,
        branch_ids=(branch.id,),
        region_ids=(),
    )
    snapshot = replace(snapshot, users=(*snapshot.users, engineer))
    source = tmp_path / "production-history.json"
    legacy = JsonUnitOfWork(source, clock=FixedClock(NOW))
    legacy.write_initial_snapshot(snapshot)
    legacy_settings = Settings(
        _env_file=None,
        storage_backend="json",
        demo_mode=True,
        zont_mode="demo",
        data_dir=tmp_path,
        state_file=source,
        auth_database_dsn=None,
        ops_database_dsn=None,
    )
    service = MonitoringService(legacy_settings, legacy, FixedClock(NOW))
    equipment = [row for row in snapshot.equipment if row.branch_id == branch.id][:2]
    for index, asset in enumerate(equipment):
        device = service.store.register(
            branch.id,
            GatewayRegistration(equipment_id=asset.id, external_id=f"zont:{index}"),
            NOW,
            simulated=bool(index),
        )
        with service.store.connection(write=True) as db:
            db.execute(
                "INSERT INTO monitor_devices(device_id,remote_id,source,rules,capabilities) "
                "VALUES(?,?,?,?,?)",
                (str(device.id), str(index), "demo" if index else "zont", "{}", '["supply_c"]'),
            )
            db.execute(
                "INSERT INTO monitor_readings VALUES(?,?,?,?,?,?,?)",
                (str(device.id), NOW.timestamp(), "supply_c", "channel-1", 45, "°C", "good"),
            )
            service.store.record(
                db,
                str(device.id),
                "monitor:boiler",
                "Historical failure",
                "critical",
                NOW.timestamp(),
                NOW.timestamp(),
            )
        service.publish_incidents({str(device.id)})
    snapshot = legacy.read_snapshot()
    assert len(snapshot.service_requests) == 2
    manifest = {
        "source_sha256": digest(source),
        "telemetry_sha256": digest(source.with_suffix(".telemetry.sqlite3")),
        "provenance": {"kind": "production", "evidence": "isolated mixed source fixture"},
        "collections": {
            name: [row["id"] for row in records]
            for name, records in snapshot_to_dict(snapshot)["collections"].items()
        },
    }
    with service.store.connection() as db:
        manifest["device_ids"] = [row["id"] for row in db.execute("SELECT id FROM devices")]
    proof = tmp_path / "provenance.json"
    proof.write_text(json.dumps(manifest), encoding="utf-8")
    rows, _source, _telemetry = plan_source(source, manifest)
    uow = runtime(pg_settings)
    transferred, status = import_source(uow, source, proof, tmp_path / "backups")
    assert status == "imported" and sum(row["eligible"] for row in rows) == sum(
        row["transferred"] for row in transferred
    )
    migrated = uow.read_snapshot()
    assert len(migrated.service_requests) == 1
    request = migrated.service_requests[0]
    assert request.data["assigned_user_id"] == str(engineer.id)
    assert not request.data["monitoring_simulated"]
    pg_settings.zont_network_id = str(owner.network_id)
    app = create_app(pg_settings)
    app.state.clock = FixedClock(NOW)
    with TestClient(app) as client:
        body(login(client))
        devices = body(client.get("/api/v1/monitoring"))["devices"]
        assert len(devices) == 1
        assert body(client.get(f"/api/v1/monitoring/devices/{devices[0]['id']}"))["readings"]
        body(client.get(f"/api/v1/service-requests/{request.id}"))
        assert "critical" in str(
            body(client.get(f"/api/v1/network-map?branch_id={branch.id}&force_branches=true"))
        )
    _, status = import_source(uow, source, proof, tmp_path / "backups")
    assert status == "already_imported" and len(uow.read_snapshot().service_requests) == 1


@pytest.mark.parametrize("restore_previous_schema", [False, True], ids=["current", "previous"])
def test_paired_backup_restore(pg_settings, tmp_path, restore_previous_schema):
    import psycopg

    from app.storage.postgres_backup import backup_pair, restore_pair

    snapshot, _owner = fixture_snapshot()
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)
    if restore_previous_schema:
        with psycopg.connect(pg_settings.ops_database_dsn.get_secret_value()) as db:
            db.execute(
                (ROOT / "backend/app/storage/migrations/ops/006_demo_dataset.down.sql").read_text(
                    encoding="utf-8"
                )
            )
    directory = tmp_path / "paired"
    backup_pair(pg_settings, directory)
    for kind, secret in (
        ("auth", pg_settings.auth_database_dsn),
        ("ops", pg_settings.ops_database_dsn),
    ):
        with psycopg.connect(secret.get_secret_value()) as db:
            db.execute(f"DROP SCHEMA {kind} CASCADE")
            db.execute("DROP TABLE public.postcode_migrations")
    assert not any(restore_pair(pg_settings, directory).values())
    assert len(uow.read_snapshot().meter_readings) == len(snapshot.meter_readings)
    app = create_app(pg_settings)
    app.state.clock = FixedClock(NOW)
    with TestClient(app) as client:
        body(login(client))
        app.state.uow.ops_dsn = psycopg.conninfo.make_conninfo(app.state.uow.ops_dsn, port=1)
        assert client.get("/api/v1/health").status_code == 503
        assert client.get("/api/v1/auth/me").status_code == 503
    assert not pg_settings.state_file.exists()


def test_assignment_history_is_reconstructed_from_audit(pg_settings):
    import psycopg

    from app.services.catalogs import make_audit_record

    snapshot, owner = fixture_snapshot()
    branches = [row.id for row in snapshot.branches if row.network_id == owner.network_id][:2]
    engineer = replace(
        owner,
        id=uuid4(),
        login=None,
        password_hash=None,
        role_code=RoleCode.ENGINEER,
        branch_ids=(branches[1],),
        region_ids=(),
    )
    initial = {
        "id": str(engineer.id),
        "role_code": "engineer",
        "branch_ids": [str(row) for row in branches],
    }
    final = initial | {"branch_ids": [str(branches[1])]}
    creation = make_audit_record(
        actor_id=owner.id,
        action="user.create",
        entity_type="user",
        entity_id=engineer.id,
        before=None,
        after=initial,
        request_id=uuid4(),
        now=NOW - timedelta(days=2),
    )
    revocation = make_audit_record(
        actor_id=owner.id,
        action="user.update",
        entity_type="user",
        entity_id=engineer.id,
        before=initial,
        after=final,
        request_id=uuid4(),
        now=NOW - timedelta(days=1),
    )
    snapshot = replace(
        snapshot, users=(*snapshot.users, engineer), audit_logs=(creation, revocation)
    )
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)
    with psycopg.connect(pg_settings.ops_database_dsn.get_secret_value()) as db:
        rows = db.execute(
            "SELECT ops_id,state,assigned_by_employee_id,assigned_at,revoked_at "
            "FROM ops.assignments WHERE assigned_to_employee_id=%s",
            (engineer.id,),
        ).fetchall()
        assert len(rows) == 2
        assert {row[0] for row in rows if row[1] == "active"} == {branches[1]}
        assert all(row[2] == owner.id and row[3] == creation.timestamp for row in rows)
        assert next(row[4] for row in rows if row[1] == "revoked") == revocation.timestamp
        assert (
            db.execute(
                "SELECT count(*) FROM ops.assignments WHERE assigned_by_employee_id IS NULL"
            ).fetchone()[0]
            > 0
        )


def test_postgres_demo_requires_explicit_mode(pg_settings):
    snapshot, _owner = fixture_snapshot()
    snapshot = replace(
        snapshot,
        is_demo=True,
        meter_readings=tuple(
            replace(row, source=ReadingSource.SEED) for row in snapshot.meter_readings
        ),
    )
    with pytest.raises(ConflictError, match="Демонстрационные"):
        runtime(pg_settings).import_snapshot(snapshot)
    demo = runtime(pg_settings, allow_demo=True)
    demo.import_snapshot(snapshot)
    with pytest.raises(ConflictError, match="демонстрационный"):
        runtime(pg_settings).read_snapshot()
    settings = pg_settings.model_copy(update={"demo_mode": True, "zont_mode": "demo"})
    app = create_app(settings)
    app.state.clock = FixedClock(NOW)
    with TestClient(app) as client:
        body(login(client))
        assert client.get("/api/v1/health").json()["is_demo"]
        first = body(
            client.post("/api/v1/monitoring/demo", json={"scenario": "normal"}, headers=ORIGIN)
        )
        second = body(
            client.post("/api/v1/monitoring/demo", json={"scenario": "gas"}, headers=ORIGIN)
        )
        assert len(first["devices"]) == len(second["devices"]) == 2


def test_postgres_startup_replaces_old_passwords_for_the_three_demo_roles(pg_settings):
    demo = runtime(pg_settings, allow_demo=True)
    snapshot, _ = build_seed_snapshot(as_of=NOW)
    demo.import_snapshot(snapshot)
    ensure_demo_engineer(demo, NOW)
    with demo.transaction() as tx:
        for user in tx.snapshot().users:
            if user.id in DEMO_ACCOUNTS:
                _, login_name = DEMO_ACCOUNTS[user.id]
                tx.users.update(
                    replace(user, login=login_name, password_hash=hash_password(PASSWORD)),
                    internal_user_scope(user),
                    expected_version=user.version,
                )
        tx.commit()

    settings = pg_settings.model_copy(update={"demo_mode": True, "zont_mode": "demo"})
    app = create_app(settings)
    revision = demo.read_snapshot().revision
    create_app(settings)
    assert demo.read_snapshot().revision == revision
    with TestClient(app) as client:
        for role, login_name in DEMO_ACCOUNTS.values():
            client.cookies.clear()
            assert login(client, login_name, PASSWORD).status_code == 401
            body(login(client, login_name, DEMO_PASSWORD))
            assert body(client.get("/api/v1/auth/me"))["role_code"] == role.value


def test_demo_mode_rejects_existing_production_database(pg_settings):
    import psycopg

    snapshot, _owner = fixture_snapshot()
    uow = runtime(pg_settings)
    uow.import_snapshot(snapshot)
    settings = pg_settings.model_copy(update={"demo_mode": True, "zont_mode": "demo"})
    with pytest.raises(ConflictError, match="рабочие данные"):
        create_app(settings)
    with psycopg.connect(pg_settings.ops_database_dsn.get_secret_value()) as db:
        assert db.execute("SELECT count(*) FROM ops.devices").fetchone()[0] == 0
        assert not db.execute("SELECT allow_demo FROM ops.dataset_policy").fetchone()[0]
    current = uow.read_snapshot()
    assert not current.is_demo
    assert current.equipment == snapshot.equipment
    assert current.branches == snapshot.branches


def test_cached_snapshot_observes_auth_revocation_after_ops_failure(pg_settings):
    snapshot, _owner = fixture_snapshot()
    runtime(pg_settings).import_snapshot(snapshot)
    app = create_app(pg_settings)
    app.state.clock = FixedClock(NOW)
    with TestClient(app) as client:
        body(login(client))

        def fail():
            raise StorageBusyError("INJECTED", "Injected operations failure")

        app.state.uow.before_ops_commit = fail
        assert client.delete("/api/v1/auth/session", headers=ORIGIN).status_code == 503
        app.state.uow.before_ops_commit = None
        assert client.get("/api/v1/auth/me").status_code == 401
