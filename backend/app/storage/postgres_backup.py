import argparse
import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.storage.postgres_uow import OPS_LOCK, PostgresUnitOfWork
from app.storage.relational import connection, migrate_database


def pg_command(binary, dsn, *arguments):
    from psycopg.conninfo import conninfo_to_dict

    values = conninfo_to_dict(dsn)
    environment = dict(os.environ)
    for key, variable in (
        ("host", "PGHOST"),
        ("port", "PGPORT"),
        ("user", "PGUSER"),
        ("password", "PGPASSWORD"),
        ("dbname", "PGDATABASE"),
        ("sslmode", "PGSSLMODE"),
    ):
        if key in values:
            environment[variable] = values[key]
    bin_dir = Path(os.environ.get("POSTGRES_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
    executable = bin_dir / (binary + (".exe" if os.name == "nt" else ""))
    result = subprocess.run(
        [str(executable), *map(str, arguments)],
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if result.returncode:
        raise ValueError(f"{binary} завершился с ошибкой. Секретные параметры скрыты.")


def checksum(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def backup_pair(settings, directory):
    auth, ops = (
        settings.auth_database_dsn.get_secret_value(),
        settings.ops_database_dsn.get_secret_value(),
    )
    directory.mkdir(parents=True, exist_ok=False)
    with connection(ops, lock=OPS_LOCK) as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (169170222,))
        revision = db.execute("SELECT revision FROM ops.state_head WHERE singleton").fetchone()
        for name, dsn in (("auth", auth), ("ops", ops)):
            pg_command(
                "pg_dump",
                dsn,
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                directory / f"{name}.dump",
            )
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "revision": revision[0] if revision else 0,
        "files": {name: checksum(directory / name) for name in ("auth.dump", "ops.dump")},
    }
    (directory / "pair.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def restore_pair(settings, directory):
    manifest = json.loads((directory / "pair.json").read_bytes())
    for name in ("auth.dump", "ops.dump"):
        if checksum(directory / name) != manifest["files"][name]:
            raise ValueError("Контрольная сумма резервной копии не совпадает.")
    dsns = (
        settings.auth_database_dsn.get_secret_value(),
        settings.ops_database_dsn.get_secret_value(),
    )
    for dsn in dsns:
        with connection(dsn) as db:
            if db.execute(
                "SELECT 1 FROM information_schema.schemata WHERE schema_name IN ('auth','ops')"
            ).fetchone():
                raise ValueError("Восстановление требует две новые пустые базы без схем auth/ops.")
    for name, dsn in zip(("auth", "ops"), dsns, strict=True):
        pg_command(
            "pg_restore",
            dsn,
            "--single-transaction",
            "--no-owner",
            "--no-acl",
            "--dbname",
            __import__("psycopg").conninfo.conninfo_to_dict(dsn)["dbname"],
            directory / f"{name}.dump",
        )
    for kind, dsn in zip(("auth", "ops"), dsns, strict=True):
        migrate_database(dsn, kind)
    uow = PostgresUnitOfWork(*dsns, allow_demo=settings.demo_mode)
    result = uow.check_links()
    if any(result.values()) or uow.read_snapshot().revision != manifest["revision"]:
        raise ValueError("После восстановления не совпадают связи или ревизия.")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["backup", "restore"])
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    settings = Settings()
    if settings.storage_backend != "postgres":
        parser.exit(1, "Требуется STORAGE_BACKEND=postgres.\n")
    try:
        result = (
            backup_pair(settings, args.directory)
            if args.command == "backup"
            else restore_pair(settings, args.directory)
        )
    except (ValueError, OSError):
        parser.exit(
            1,
            "Операция резервирования не завершена. "
            "Проверьте файлы, доступ и пустоту целевых баз.\n",
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
