"""Prepare or verify an initial PostgreSQL import of branch metadata."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from app.storage.codec import encode_snapshot_bytes, snapshot_to_dict
from app.storage.dataset_base import DatasetBase
from app.storage.json_uow import (
    acquire_file_lock,
    decode_and_validate_snapshot,
    load_and_validate_snapshot,
)


def project_metadata(snapshot: dict[str, Any]) -> dict[str, list[tuple]]:
    collections = snapshot["collections"]
    branches = []
    responsibles = []
    photo_positions = {}
    for original in collections["branches"]:
        branch = dict(original)
        branch_id = branch["id"]
        responsibles.extend(
            (branch_id, user_id, position)
            for position, user_id in enumerate(branch.pop("responsible_user_ids"))
        )
        photo_positions.update(
            ((branch_id, photo_id), position)
            for position, photo_id in enumerate(branch.pop("photo_ids"))
        )
        branches.append((branch_id, branch.get("dataset_code"), branch))
    rows = {
        "users": [(record["id"], record) for record in collections["users"]],
        "branches": branches,
        "responsibles": responsibles,
        "photos": [
            (
                record["id"],
                record["branch_id"],
                photo_positions.pop((record["branch_id"], record["id"]), None),
                record,
            )
            for record in collections["media"]
        ],
    }
    if photo_positions:
        raise ValueError("Связь карточки и фотографии не найдена в исходных метаданных.")
    return rows


def metadata_digest(rows: dict[str, list[tuple]]) -> str:
    return hashlib.sha256(
        json.dumps({name: sorted(values) for name, values in rows.items()}, sort_keys=True)
        .encode("utf-8")
    ).hexdigest()


def read_metadata(cursor) -> dict[str, list[tuple]]:
    queries = {
        "users": "SELECT id::text, record FROM ops_metadata.users",
        "branches": "SELECT id::text, dataset_code, record FROM ops_metadata.branches",
        "responsibles": (
            "SELECT branch_id::text, user_id::text, position FROM ops_metadata.responsibles"
        ),
        "photos": "SELECT id::text, branch_id::text, position, record FROM ops_metadata.photos",
    }
    result = {}
    for name, query in queries.items():
        cursor.execute(query)
        result[name] = cursor.fetchall()
    return result


def insert_metadata(cursor, rows: dict[str, list[tuple]]) -> None:
    from psycopg.types.json import Jsonb

    cursor.executemany(
        "INSERT INTO ops_metadata.users (id, record) VALUES (%s, %s)",
        [(record_id, Jsonb(record)) for record_id, record in rows["users"]],
    )
    cursor.executemany(
        "INSERT INTO ops_metadata.branches (id, dataset_code, record) VALUES (%s, %s, %s)",
        [(record_id, code, Jsonb(record)) for record_id, code, record in rows["branches"]],
    )
    cursor.executemany(
        "INSERT INTO ops_metadata.responsibles (branch_id, user_id, position) VALUES (%s, %s, %s)",
        rows["responsibles"],
    )
    cursor.executemany(
        "INSERT INTO ops_metadata.photos (id, branch_id, position, record) VALUES (%s, %s, %s, %s)",
        [
            (record_id, branch_id, position, Jsonb(record))
            for record_id, branch_id, position, record in rows["photos"]
        ],
    )


def import_metadata(dsn: str, revision: int, rows: dict[str, list[tuple]]) -> None:
    import psycopg

    sql_path = Path(__file__).with_name("migrations") / "001_ops_metadata.sql"
    digest = metadata_digest(rows)
    with psycopg.connect(dsn, connect_timeout=5) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(169170217)")
        cursor.execute(sql_path.read_text(encoding="utf-8"))
        cursor.execute(
            "SELECT source_revision, source_digest FROM ops_metadata.import_source"
        )
        source = cursor.fetchone()
        if source is not None:
            if source != (revision, digest):
                raise ValueError("База уже содержит импорт из другого снимка.")
        else:
            insert_metadata(cursor, rows)
            cursor.execute(
                "INSERT INTO ops_metadata.import_source (source_revision, source_digest) "
                "VALUES (%s, %s)",
                (revision, digest),
            )
        for name, actual in read_metadata(cursor).items():
            if sorted(actual) != sorted(rows[name]):
                raise ValueError(f"Импорт не прошёл сверку набора записей {name}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Первичный импорт метаданных ОПС в PostgreSQL.")
    parser.add_argument("--state-file", type=Path, required=True)
    parser.add_argument("--dataset-index", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true")
    action.add_argument("--activate", action="store_true")
    action.add_argument("--export", type=Path)
    args = parser.parse_args()
    base = DatasetBase(args.dataset_index) if args.dataset_index else None
    dsn = os.environ.get("OPS_METADATA_DSN")
    if (args.apply or args.activate or args.export) and not dsn:
        parser.error("Для подключения задайте OPS_METADATA_DSN.")
    from app.storage.ops_metadata_runtime import OpsMetadataRuntime

    with acquire_file_lock(args.state_file, exclusive=args.activate, timeout_seconds=5):
        if args.export:
            payload = OpsMetadataRuntime(dsn, args.state_file).read()
            decode_and_validate_snapshot(payload, base)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            with os.fdopen(os.open(args.export, flags, 0o600), "wb") as dest:
                dest.write(payload)
                dest.flush()
                os.fsync(dest.fileno())
            return
        snapshot = load_and_validate_snapshot(args.state_file, base)
        source = base.overlay(snapshot) if base else snapshot
        rows = project_metadata(snapshot_to_dict(source))
        if args.apply or args.activate:
            import_metadata(dsn, snapshot.revision, rows)
        if args.activate:
            OpsMetadataRuntime(dsn, args.state_file).initialize(encode_snapshot_bytes(source))
    print(json.dumps({name: len(records) for name, records in rows.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
