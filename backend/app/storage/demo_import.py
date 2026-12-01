import argparse
import json
import shutil
import sqlite3
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from app.config import Settings
from app.domain.common import ConflictError, DomainError, RoleCode
from app.seed.demo_users import demo_accounts_with_shared_password
from app.storage.codec import decode_snapshot_bytes
from app.storage.dataset_base import DatasetBase
from app.storage.json_uow import acquire_file_lock
from app.storage.postgres_cli import TELEMETRY_TABLES, digest, write_telemetry
from app.storage.postgres_uow import OPS_LOCK, PostgresUnitOfWork
from app.storage.relational import MODELS, connection, encode_json
from app.storage.validator import validate_snapshot


def select_zont_sites(snapshot, index, preferred=None):
    settlements = {row.id: row for row in snapshot.settlements}
    regions = {row.id: row for row in snapshot.regions}
    groups = defaultdict(list)
    summary = defaultdict(lambda: {"ops": 0, "gas_ops": 0, "suitable_ops": 0})
    with ZipFile(index) as archive:
        for branch in snapshot.branches:
            if (
                not branch.dataset_code
                or not branch.dataset_code.startswith("OPS-")
                or branch.dataset_code.startswith("OPS-P")
            ):
                continue
            settlement = settlements[branch.settlement_id]
            summary[settlement.id]["ops"] += 1
            if branch.heating_kind != "gas":
                continue
            summary[settlement.id]["gas_ops"] += 1
            view = json.loads(archive.read(f"branches/{branch.id}.json"))
            passport = view["passport"]
            if passport.get("object_type") not in {
                "urban_main",
                "urban_standard",
                "urban_compact",
                "district_hub",
            }:
                continue
            if branch.weekly_open_hours < 40 or passport.get("weather_control") != "True":
                continue
            if (
                passport.get("heating_fuel") != "natural_gas"
                or Decimal(passport.get("boiler_count", "0")) < 1
            ):
                continue
            if not any(
                row.branch_id == branch.id and row.name == "Котёл" for row in snapshot.equipment
            ):
                continue
            summary[settlement.id]["suitable_ops"] += 1
            groups[settlement.id].append((branch, passport))
    ranked = sorted(
        groups,
        key=lambda identifier: (
            -len(groups[identifier]),
            -summary[identifier]["gas_ops"],
            settlements[identifier].name,
        ),
    )
    if not ranked:
        raise ValueError("В наборе нет подходящего городского кластера газовых котельных.")
    selected_city = ranked[0]
    if preferred:
        selected_city = next(
            (
                city
                for city, sites in groups.items()
                if any(branch.dataset_code == preferred for branch, _passport in sites)
            ),
            None,
        )
        if selected_city is None:
            raise ValueError("Указанное ОПС не соответствует критериям газового мониторинга.")
    sites = sorted(
        groups[selected_city],
        key=lambda item: (
            -Decimal(item[1]["heated_area_m2"]),
            item[0].postal_code,
        ),
    )
    main = next(
        (branch for branch, _passport in sites if branch.dataset_code == preferred), sites[0][0]
    )
    result = {
        "city": settlements[selected_city].name,
        "region": regions[settlements[selected_city].region_id].name,
        "main_ops_id": str(main.id),
        "main_code": main.dataset_code,
        "main_postal_code": main.postal_code,
        "sites": [
            {
                "ops_id": str(branch.id),
                "code": branch.dataset_code,
                "postal_code": branch.postal_code,
                "heated_area_m2": passport["heated_area_m2"],
                "boiler_capacity_kw": passport["boiler_capacity_kw"],
                "weekly_open_hours": str(branch.weekly_open_hours),
            }
            for branch, passport in sites
        ],
        "cities": [
            {"city": settlements[identifier].name, **summary[identifier]} for identifier in ranked
        ],
    }
    return main, tuple(branch.id for branch, _passport in sites), result


def read_telemetry(path):
    with sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {
            name: [dict(row) for row in db.execute(f'SELECT * FROM "{name}"')]
            for name in TELEMETRY_TABLES
            if name in tables
        }


def compose_demo_snapshot(snapshot, legacy, telemetry, target, sites):
    if len(legacy.branches) != 64:
        raise ValueError("Для переноса ZONT ожидается известный изолированный снимок на 64 ОПС.")
    if {row.id for row in snapshot.branches}.intersection(row.id for row in legacy.branches):
        raise ValueError("Идентификаторы исключённого набора 64 пересекаются с большим набором.")
    demos = {
        row["device_id"] for row in telemetry.get("monitor_devices", []) if row["source"] == "demo"
    }
    devices = [
        row for row in telemetry.get("devices", []) if row["simulated"] and row["id"] in demos
    ]
    if not devices:
        raise ValueError("В источнике отсутствуют демонстрационные устройства ZONT.")
    ids = {row["id"] for row in devices}
    old_ops = {row["branch_id"] for row in devices}
    if len(old_ops) != 1:
        raise ValueError("Перенос нескольких исходных ОПС требует отдельного соответствия.")
    old_ops_id = next(iter(old_ops))
    assets = {UUID(row["equipment_id"]) for row in devices}
    incident_ids = {row["id"] for row in telemetry.get("incidents", []) if row["device_id"] in ids}
    selected = {}
    for name, rows in telemetry.items():
        if name == "devices":
            selected[name] = [dict(row, branch_id=str(target.id)) for row in devices]
        elif name == "monitor_runs":
            selected[name] = []
            for row in rows:
                linked = set(json.loads(row["device_ids"])) & ids
                if linked:
                    selected[name].append(dict(row, device_ids=json.dumps(sorted(linked))))
        elif name in {"metadata", "monitor_leases"}:
            selected[name] = []
        else:
            selected[name] = [
                row
                for row in rows
                if (
                    row["device_id"] in ids
                    if "device_id" in row
                    else row["incident_id"] in incident_ids
                    if "incident_id" in row
                    else False
                )
            ]
    users = {row.id: row for row in snapshot.users}
    for user in legacy.users:
        if user.role_code not in {RoleCode.NETWORK_OWNER, RoleCode.ENGINEER, RoleCode.EMPLOYEE}:
            continue
        assigned = (
            sites
            if user.role_code == RoleCode.ENGINEER
            else ((target.id,) if user.role_code == RoleCode.EMPLOYEE else ())
        )
        users[user.id] = replace(
            user,
            branch_ids=assigned,
            region_ids=(),
            network_id=(
                target.network_id
                if user.role_code in {RoleCode.NETWORK_OWNER, RoleCode.ENGINEER}
                else None
            ),
        )
    requests = tuple(
        replace(row, branch_id=target.id)
        for row in legacy.service_requests
        if str(row.data.get("telemetry_incident_id")) in incident_ids
    )
    task_ids = {UUID(row.data["task_id"]) for row in requests if row.data.get("task_id")}
    tasks = tuple(
        replace(row, branch_id=target.id) for row in legacy.maintenance_tasks if row.id in task_ids
    )
    media_ids = {UUID(photo["id"]) for row in requests for photo in row.data.get("photos", ())}
    entities = assets | task_ids | {row.id for row in requests}
    result = replace(
        snapshot,
        users=tuple(users.values()),
        equipment=(
            *snapshot.equipment,
            *(replace(row, branch_id=target.id) for row in legacy.equipment if row.id in assets),
        ),
        service_requests=requests,
        maintenance_tasks=tasks,
        maintenance_logs=tuple(row for row in legacy.maintenance_logs if row.task_id in task_ids),
        notifications=tuple(row for row in legacy.notifications if row.task_id in task_ids),
        audit_logs=tuple(row for row in legacy.audit_logs if row.entity_id in entities),
        media=tuple(
            replace(row, branch_id=target.id) for row in legacy.media if row.id in media_ids
        ),
        sessions=(),
        import_previews=(),
        idempotency_records=(),
    )
    demo_accounts = {
        user.id: user for user in demo_accounts_with_shared_password(result, initialize=True)
    }
    result = replace(result, users=tuple(demo_accounts.get(user.id, user) for user in result.users))
    validate_snapshot(result)
    mapping = [
        {
            "entity_type": "branch",
            "source_id": old_ops_id,
            "target_id": str(target.id),
            "source_ops_id": old_ops_id,
            "target_ops_id": str(target.id),
        }
    ]
    for entity_type, records in (
        ("equipment", result.equipment[-len(assets) :]),
        ("request", requests),
        ("task", tasks),
    ):
        mapping.extend(
            {
                "entity_type": entity_type,
                "source_id": str(row.id),
                "target_id": str(row.id),
                "source_ops_id": old_ops_id,
                "target_ops_id": str(target.id),
            }
            for row in records
        )
    mapping.extend(
        {
            "entity_type": "device",
            "source_id": row["id"],
            "target_id": row["id"],
            "source_ops_id": old_ops_id,
            "target_ops_id": str(target.id),
        }
        for row in devices
    )
    return result, selected, mapping


def prepare_plan(source, index, zont_source, preferred=None):
    base = DatasetBase(index)
    snapshot = base.merge(decode_snapshot_bytes(source.read_bytes()))
    if snapshot.seed_version != 21 or not snapshot.is_demo or len(snapshot.branches) < 2000:
        raise ValueError("Разрешён только демонстрационный набор 2.1 на 2000+ ОПС.")
    with ZipFile(index) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    if set(map(str, (row.id for row in snapshot.branches))) != set(manifest["branch_codes"]):
        raise ValueError("Список ОПС не совпадает с индексом 2.1.")
    target, sites, selection = select_zont_sites(snapshot, index, preferred)
    legacy = decode_snapshot_bytes(zont_source.read_bytes())
    telemetry = read_telemetry(zont_source.with_suffix(".telemetry.sqlite3"))
    snapshot, telemetry, mapping = compose_demo_snapshot(snapshot, legacy, telemetry, target, sites)
    key = "demo-2.1:" + ":".join(
        (
            digest(source),
            digest(index),
            digest(zont_source),
            digest(zont_source.with_suffix(".telemetry.sqlite3")),
            str(target.id),
        )
    )
    report = {
        "dataset_kind": "demonstration",
        "source": str(source.resolve()),
        "index": str(index.resolve()),
        "zont_source": str(zont_source.resolve()),
        "source_key": key,
        "excluded_legacy_branches": 64,
        "selection": selection,
        "counts": {name: len(getattr(snapshot, name)) for name in MODELS},
        "telemetry_counts": {name: len(rows) for name, rows in telemetry.items()},
        "entity_mappings": mapping,
    }
    return snapshot, telemetry, manifest, report


def write_dataset_details(db, index, manifest):
    from psycopg.types.json import Jsonb

    db.execute(
        "INSERT INTO ops.dataset_metadata(version,source_sha256,manifest) VALUES(%s,%s,%s)",
        (21, manifest["source_sha256"], Jsonb(manifest)),
    )
    with ZipFile(index) as archive:
        with (
            db.cursor() as cursor,
            cursor.copy(
                "COPY ops.dataset_branch_details(ops_id,branch_code,is_peer,passport,"
                "passport_history) FROM STDIN"
            ) as copier,
        ):
            for member in archive.namelist():
                if member.startswith("branches/") and member.endswith(".json"):
                    view = json.loads(archive.read(member))
                    copier.write_row(
                        (
                            member[9:-5],
                            view["branch_code"],
                            view["branch_code"].startswith("OPS-P"),
                            Jsonb(view["passport"]),
                            Jsonb(view["passport_history"]),
                        )
                    )
        with (
            db.cursor() as cursor,
            cursor.copy(
                "COPY ops.dataset_monthly_values(ops_id,month,resource,unit,actual,cost_rub,"
                "forecast,forecast_source) FROM STDIN"
            ) as copier,
        ):
            for member in archive.namelist():
                if member.startswith("branches/") and member.endswith(".json"):
                    view = json.loads(archive.read(member))
                    for month, resources in view["months"].items():
                        for resource, values in resources.items():
                            copier.write_row(
                                (
                                    member[9:-5],
                                    month,
                                    resource,
                                    values.get("unit"),
                                    values.get("actual"),
                                    values.get("cost_rub"),
                                    values.get("forecast"),
                                    values.get("forecast_source"),
                                )
                            )
        with (
            db.cursor() as cursor,
            cursor.copy(
                "COPY ops.dataset_cost_rounding(ops_id,resource_type_id,month,quantity,rate,"
                "fee,published) FROM STDIN"
            ) as copier,
        ):
            for row in json.loads(archive.read("cost-rounding.json")):
                copier.write_row(row)


def import_plan(settings, source, index, zont_source, backup_dir, preferred=None):
    with acquire_file_lock(zont_source, exclusive=True):
        snapshot, telemetry, manifest, report = prepare_plan(source, index, zont_source, preferred)
        destination = backup_dir / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        destination.mkdir(parents=True, exist_ok=False)
        shutil.copy2(source, destination / "dataset-state.json")
        shutil.copy2(index, destination / index.name)
        shutil.copy2(zont_source, destination / "zont-state.json")
        with (
            sqlite3.connect(
                f"file:{zont_source.with_suffix('.telemetry.sqlite3').resolve().as_posix()}?mode=ro",
                uri=True,
            ) as src,
            sqlite3.connect(destination / "zont-state.telemetry.sqlite3") as dst,
        ):
            src.backup(dst)
    uow = PostgresUnitOfWork(
        settings.auth_database_dsn.get_secret_value(),
        settings.ops_database_dsn.get_secret_value(),
        allow_demo=True,
    )
    with connection(uow.ops_dsn, lock=OPS_LOCK) as db:
        if db.execute(
            "SELECT 1 FROM ops.import_runs WHERE source_key=%s", (report["source_key"],)
        ).fetchone():
            return report | {"status": "already_imported"}
        previous = uow._load(db)
        if previous.users or previous.branches:
            raise ConflictError("IMPORT_TARGET_NOT_EMPTY", "Импорт требует пустые целевые таблицы.")
        db.execute("SET LOCAL statement_timeout='5min'")
        uow._write(db, snapshot, previous)
        write_telemetry(db, telemetry)
        write_dataset_details(db, index, manifest)
        for row in report["entity_mappings"]:
            db.execute(
                "INSERT INTO ops.import_entity_mappings(source_key,entity_type,source_id,target_id,"
                "source_ops_id,target_ops_id,reason) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (
                    report["source_key"],
                    row["entity_type"],
                    row["source_id"],
                    row["target_id"],
                    row["source_ops_id"],
                    row["target_ops_id"],
                    "User-authorized demo relocation; gas boiler city cluster",
                ),
            )
        db.execute("INSERT INTO ops.import_runs(source_key) VALUES(%s)", (report["source_key"],))
    return report | {"status": "imported", "backup_directory": str(destination)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "import"])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--zont-source", type=Path, required=True)
    parser.add_argument("--branch-code")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--backup-dir", type=Path, default=Path("outputs/postgres-backups/demo-import")
    )
    args = parser.parse_args()
    try:
        if args.command == "plan":
            _snapshot, _telemetry, _manifest, result = prepare_plan(
                args.source, args.index, args.zont_source, args.branch_code
            )
            result["status"] = "validated_without_writes"
        else:
            result = import_plan(
                Settings(),
                args.source,
                args.index,
                args.zont_source,
                args.backup_dir,
                args.branch_code,
            )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(encode_json(result))
        print(
            json.dumps(
                {
                    "status": result["status"],
                    "branches": result["counts"]["branches"],
                    "readings": result["counts"]["meter_readings"],
                    "city": result["selection"]["city"],
                    "main_ops": result["selection"]["main_postal_code"],
                    "telemetry": result["telemetry_counts"],
                },
                ensure_ascii=False,
            )
        )
    except (ValueError, DomainError) as exc:
        print(
            json.dumps(
                {"error": exc.code if isinstance(exc, DomainError) else str(exc)},
                ensure_ascii=False,
            )
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
