import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

from app.config import Settings
from app.domain.common import DomainError
from app.storage.codec import decode_snapshot_bytes
from app.storage.json_uow import acquire_file_lock
from app.storage.postgres_uow import OPS_LOCK, PostgresUnitOfWork, empty_snapshot
from app.storage.relational import connection, encode_json, migrate_database
from app.storage.validator import validate_snapshot

ROOT = Path(__file__).resolve().parents[3]
TELEMETRY_TABLES = (
    "devices",
    "samples",
    "slots",
    "daily",
    "incidents",
    "acknowledgements",
    "metadata",
    "incident_details",
    "monitor_devices",
    "monitor_readings",
    "monitor_runs",
    "monitor_leases",
)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def forbidden_path(path):
    parts = {part.lower() for part in path.resolve().parts}
    return bool(parts.intersection({"synthetic", "zont-demo", "tests", "fixtures"}))


def counts_row(path, entity, found, *, eligible=0, excluded=0, reason="", evidence=""):
    return {
        "path": str(path.resolve()),
        "format": path.suffix,
        "entity": entity,
        "found": found,
        "eligible": eligible,
        "transferred": 0,
        "excluded": excluded,
        "ambiguous": found - eligible - excluded,
        "reason": reason,
        "evidence": evidence,
    }


def has_demo_marker(value):
    if isinstance(value, dict):
        if value.get("monitoring_simulated") is True or value.get("simulated") is True:
            return True
        return any(has_demo_marker(item) for item in value.values())
    if isinstance(value, list):
        return any(has_demo_marker(item) for item in value)
    return isinstance(value, str) and value.startswith("[Демо]")


def inspect_source(path, manifest=None):
    rows = []
    if path.suffix == ".zip":
        with ZipFile(path) as archive:
            names = archive.namelist()
            meta = json.loads(archive.read("manifest.json")) if "manifest.json" in names else {}
            synthetic = (
                forbidden_path(path)
                or meta.get("synthetic")
                or meta.get("source_schema")
                in {
                    "2.0-network",
                    "2.1-network",
                }
            )
            for member in names:
                if member.endswith(".csv"):
                    with archive.open(member) as raw:
                        reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                        found = max(0, sum(1 for _ in reader) - 1)
                    rows.append(
                        counts_row(
                            path,
                            member,
                            found,
                            excluded=found if synthetic else 0,
                            reason="synthetic" if synthetic else "unconfirmed_archive",
                            evidence="manifest/code app.seed.dataset" if meta else "source_path",
                        )
                    )
                elif member.endswith(".json") and member != "manifest.json":
                    value = json.loads(archive.read(member))
                    if isinstance(value, list):
                        rows.append(
                            counts_row(
                                path,
                                member,
                                len(value),
                                excluded=len(value) if synthetic else 0,
                                reason="synthetic" if synthetic else "unconfirmed_archive",
                            )
                        )
        return rows, None
    if path.suffix == ".sqlite3":
        with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as db:
            for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall():
                if name not in TELEMETRY_TABLES:
                    continue
                found = db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
                excluded = found if forbidden_path(path) else 0
                rows.append(
                    counts_row(
                        path,
                        name,
                        found,
                        excluded=excluded,
                        reason="demo_source" if excluded else "requires_device_provenance",
                    )
                )
        return rows, None
    source = json.loads(path.read_bytes())
    if not isinstance(source, dict) or "collections" not in source:
        return rows, None
    synthetic = forbidden_path(path) or source.get("is_demo") or source.get("seed_version") == 21
    approved = (
        not synthetic
        and manifest
        and manifest.get("source_sha256") == digest(path)
        and manifest.get("provenance", {}).get("kind") == "production"
        and manifest.get("provenance", {}).get("evidence")
    )
    selected = {}
    for name, records in source["collections"].items():
        allow = set(manifest.get("collections", {}).get(name, [])) if approved else set()
        usable = [
            record
            for record in records
            if record["id"] in allow
            and name not in {"sessions", "import_previews"}
            and not (name == "meter_readings" and record.get("source") == "seed")
            and not has_demo_marker(record)
            and not record.get("title", "").startswith("[Демо]")
            and record.get("login") not in {"demo-owner", "demo-engineer", "demo-employee"}
        ]
        selected[name] = usable
        excluded = len(records) if synthetic else (len(records) - len(usable) if approved else 0)
        rows.append(
            counts_row(
                path,
                name,
                len(records),
                eligible=len(usable),
                excluded=excluded,
                reason="synthetic_state"
                if synthetic
                else (
                    "explicit_provenance_allowlist" if approved else "missing_provenance_manifest"
                ),
                evidence="is_demo/seed_version/source_path"
                if synthetic
                else (manifest["provenance"]["evidence"] if approved else ""),
            )
        )
    if approved:
        source["collections"] = selected
        return rows, source
    return rows, None


def telemetry_selection(path, manifest):
    if forbidden_path(path) or manifest.get("telemetry_sha256") != digest(path):
        raise ValueError("Нет подтверждения происхождения файла телеметрии.")
    allowed = set(manifest.get("device_ids", []))
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        records = {
            name: [dict(row) for row in db.execute(f'SELECT * FROM "{name}"')]
            for name in TELEMETRY_TABLES
            if name in tables
        }
    real = {
        row["id"]
        for row in records.get("devices", [])
        if row["id"] in allowed
        and not row["simulated"]
        and not row["external_id"].startswith(("demo:", "demo-", "synthetic:"))
    }
    bad_monitors = {
        row["device_id"] for row in records.get("monitor_devices", []) if row["source"] != "zont"
    }
    real -= bad_monitors
    incident_ids = {row["id"] for row in records.get("incidents", []) if row["device_id"] in real}
    selected = {}
    for name, values in records.items():
        selected[name] = [
            row
            for row in values
            if (
                row["id"] in real
                if name == "devices"
                else row["device_id"] in real
                if "device_id" in row
                else row["incident_id"] in incident_ids
                if "incident_id" in row
                else False
            )
        ]
    return selected


def write_telemetry(db, selected):
    for name in TELEMETRY_TABLES:
        for row in selected.get(name, []):
            columns = list(row)
            statement = (
                f"INSERT INTO ops.{name} ("
                + ",".join(f'"{c}"' for c in columns)
                + ") VALUES ("
                + ",".join(["%s"] * len(columns))
                + ") ON CONFLICT DO NOTHING"
            )
            db.execute(statement, tuple(row.values()))


def plan_source(path, manifest):
    rows, source = inspect_source(path, manifest)
    telemetry_path = path.with_suffix(".telemetry.sqlite3")
    telemetry = {}
    if telemetry_path.is_file():
        telemetry_rows, _ = inspect_source(telemetry_path)
        if source is not None and manifest.get("device_ids"):
            telemetry = telemetry_selection(telemetry_path, manifest)
            for row in telemetry_rows:
                row["eligible"] = len(telemetry.get(row["entity"], []))
                row["excluded"] = row["found"] - row["eligible"]
                row["ambiguous"] = 0
                row["reason"] = "device_provenance_and_dependencies"
        rows.extend(telemetry_rows)
    if source is not None:
        allowed_incidents = {row["id"] for row in telemetry.get("incidents", [])}
        kept = []
        for record in source["collections"].get("service_requests", []):
            incident = record.get("data", {}).get("telemetry_incident_id")
            if incident and incident not in allowed_incidents:
                continue
            kept.append(record)
        for row in rows:
            if row["path"] == str(path.resolve()) and row["entity"] == "service_requests":
                removed = row["eligible"] - len(kept)
                row["eligible"] -= removed
                row["excluded"] += removed
        source["collections"]["service_requests"] = kept
        raw = json.loads(path.read_bytes())["collections"]
        kept_ids = {record["id"] for record in kept}
        banned_tasks = {
            record.get("data", {}).get("task_id")
            for record in raw.get("service_requests", [])
            if record["id"] not in kept_ids
        }
        for collection, field in (
            ("maintenance_tasks", "id"),
            ("maintenance_logs", "task_id"),
            ("notifications", "task_id"),
        ):
            original = source["collections"].get(collection, [])
            cleaned = [record for record in original if record.get(field) not in banned_tasks]
            source["collections"][collection] = cleaned
            for row in rows:
                if row["path"] == str(path.resolve()) and row["entity"] == collection:
                    removed = len(original) - len(cleaned)
                    row["eligible"] -= removed
                    row["excluded"] += removed
        selected_ids = {
            record["id"] for records in source["collections"].values() for record in records
        }
        banned_ids = {record["id"] for records in raw.values() for record in records} - selected_ids
        for collection in ("audit_logs", "idempotency_records"):
            original = source["collections"].get(collection, [])
            cleaned = [
                record
                for record in original
                if record.get("entity_id") not in banned_ids
                and record.get("response", {}).get("id") not in banned_ids
            ]
            source["collections"][collection] = cleaned
            for row in rows:
                if row["path"] == str(path.resolve()) and row["entity"] == collection:
                    removed = len(original) - len(cleaned)
                    row["eligible"] -= removed
                    row["excluded"] += removed
    return rows, source, telemetry


def import_source(uow, path, manifest_path, backup_dir):
    manifest = json.loads(manifest_path.read_bytes())
    with acquire_file_lock(path, exclusive=True):
        rows, source, telemetry = plan_source(path, manifest)
        if source is None:
            raise ValueError("Источник не содержит подтверждённых рабочих записей.")
        telemetry_path = path.with_suffix(".telemetry.sqlite3")
        source_key = digest(path) + ":" + digest(manifest_path)
        if any(
            (row.get("password_hash") or "").startswith("pgref:")
            for row in source["collections"].get("users", [])
        ):
            from app.storage.postgres_credentials import PostgresCredentialStore

            legacy = os.environ.get("LEGACY_AUTH_DATABASE_DSN")
            if not legacy:
                raise ValueError("Для ссылок на прежние хеши задайте LEGACY_AUTH_DATABASE_DSN.")
            source = json.loads(PostgresCredentialStore(legacy, path).hydrate(encode_json(source)))
        snapshot = decode_snapshot_bytes(encode_json(source))
        validate_snapshot(snapshot)
        destination = backup_dir / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + "-" + digest(path)[:12]
        )
        destination.mkdir(parents=True, exist_ok=False)
        shutil.copy2(path, destination / path.name)
        shutil.copy2(manifest_path, destination / "provenance.json")
        if telemetry:
            with (
                sqlite3.connect(f"file:{telemetry_path.as_posix()}?mode=ro", uri=True) as src,
                sqlite3.connect(destination / telemetry_path.name) as dst,
            ):
                src.backup(dst)
        with connection(uow.ops_dsn, lock=OPS_LOCK) as db:
            exists = db.execute(
                "SELECT 1 FROM ops.import_runs WHERE source_key=%s", (source_key,)
            ).fetchone()
            if exists:
                for row in rows:
                    row["transferred"] = row["eligible"]
                return rows, "already_imported"
            previous = uow._load(db)
            if any(getattr(previous, name) for name in ("users", "branches", "meter_readings")):
                raise ValueError("Первичный импорт требует пустую рабочую базу.")
            uow._write(db, snapshot, previous)
            write_telemetry(db, telemetry)
            db.execute("INSERT INTO ops.import_runs(source_key) VALUES(%s)", (source_key,))
        for row in rows:
            row["transferred"] = row["eligible"]
        return rows, "imported"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["inventory", "dry-run", "migrate", "import", "check", "init-empty"]
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--root", type=Path, action="append")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--backup-dir", type=Path, default=ROOT / "outputs/postgres-backups")
    args = parser.parse_args()
    try:
        result = {}
        failed = False
        if args.command in {"inventory", "dry-run"}:
            paths = (
                [args.source]
                if args.source
                else sorted(
                    {
                        path
                        for root in (args.root or [ROOT])
                        for directory in ("data", "backend/data", "outputs/zont-demo")
                        for path in (root / directory).rglob("*")
                        if path.suffix in {".json", ".zip", ".sqlite3"} and path.is_file()
                    }
                )
            )
            manifest = json.loads(args.manifest.read_bytes()) if args.manifest else None
            result = {
                "sources": [row for path in paths for row in inspect_source(path, manifest)[0]]
            }
            if args.command == "dry-run" and args.source and manifest:
                rows, source, _telemetry = plan_source(args.source, manifest)
                result = {"sources": rows, "references": "not_applicable"}
                if source is not None:
                    try:
                        validate_snapshot(decode_snapshot_bytes(encode_json(source)))
                        result["references"] = "valid"
                    except DomainError as exc:
                        result["references"] = exc.code
                        failed = True
        else:
            settings = Settings()
            if settings.storage_backend != "postgres":
                raise ValueError("Команда требует STORAGE_BACKEND=postgres.")
            auth, ops = (
                settings.auth_database_dsn.get_secret_value(),
                settings.ops_database_dsn.get_secret_value(),
            )
            uow = PostgresUnitOfWork(auth, ops, allow_demo=settings.demo_mode)
            if args.command == "migrate":
                migrate_database(auth, "auth")
                migrate_database(ops, "ops")
                result = {"migrations": "applied"}
            elif args.command == "init-empty":
                uow.import_snapshot(empty_snapshot())
                result = {"initialized": "empty", "synthetic_records": 0}
            elif args.command == "check":
                result = uow.check_links()
                result["revision"] = uow.read_snapshot().revision
                failed = any(
                    result[name]
                    for name in (
                        "accounts_without_profile",
                        "profiles_without_credentials",
                        "duplicate_bindings",
                    )
                )
                result["consistent"] = not failed
            else:
                if not args.source or not args.manifest:
                    raise ValueError("Укажите --source и --manifest.")
                rows, status = import_source(uow, args.source, args.manifest, args.backup_dir)
                result = {"status": status, "sources": rows}
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_bytes(encode_json(result))
        print(json.dumps(result, ensure_ascii=False))
        if failed:
            raise SystemExit(1)
    except (DomainError, ValueError) as exc:
        print(
            json.dumps(
                {"error": exc.code if isinstance(exc, DomainError) else str(exc)},
                ensure_ascii=False,
            )
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
