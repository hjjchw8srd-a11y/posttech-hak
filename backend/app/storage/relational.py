import json
import types
from contextlib import contextmanager
from dataclasses import MISSING, fields
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Literal, Union, get_args, get_origin, get_type_hints
from uuid import UUID

from app.domain import common
from app.domain.common import StorageBusyError

MODELS = {
    "networks": common.NetworkRecord,
    "roles": common.RoleRecord,
    "users": common.UserRecord,
    "regions": common.RegionRecord,
    "settlements": common.SettlementRecord,
    "branch_types": common.BranchTypeRecord,
    "equipment_types": common.EquipmentTypeRecord,
    "resource_types": common.ResourceTypeRecord,
    "maintenance_types": common.MaintenanceTypeRecord,
    "contractors": common.ContractorRecord,
    "branches": common.BranchRecord,
    "equipment": common.EquipmentRecord,
    "meters": common.MeterRecord,
    "meter_readings": common.ReadingRecord,
    "tariffs": common.TariffRecord,
    "visitor_statistics": common.VisitorRecord,
    "maintenance_tasks": common.TaskRecord,
    "maintenance_logs": common.MaintenanceLogRecord,
    "custom_field_definitions": common.CustomFieldRecord,
    "custom_field_values": common.CustomFieldValueRecord,
    "notifications": common.NotificationRecord,
    "audit_logs": common.AuditRecord,
    "sessions": common.SessionRecord,
    "import_previews": common.ImportPreviewRecord,
    "idempotency_records": common.IdempotencyRecord,
    "media": common.MediaRecord,
    "monthly_receipts": common.MonthlyReceiptRecord,
    "service_requests": common.ServiceRequestRecord,
    "engineering_records": common.EngineeringRecord,
}
EXCLUDED = {
    "users": {"branch_ids", "region_ids", "login", "password_hash", "must_change_password"},
    "branches": {"responsible_user_ids", "photo_ids"},
}


def table_for(collection):
    return (
        "auth.sessions"
        if collection == "sessions"
        else ("ops.employees" if collection == "users" else f"ops.{collection}")
    )


@lru_cache
def column_types(collection):
    hints = get_type_hints(MODELS[collection])
    result = {}
    for item in fields(MODELS[collection]):
        if item.name in EXCLUDED.get(collection, set()):
            continue
        hint = hints[item.name]
        nullable = type(None) in get_args(hint)
        if get_origin(hint) in (Union, types.UnionType):
            alternatives = [t for t in get_args(hint) if t is not type(None)]
            if len(alternatives) == 1:
                hint = alternatives[0]
            elif all(isinstance(t, type) and issubclass(t, str) for t in alternatives):
                hint = str
        sql_type = {
            UUID: "UUID",
            datetime: "TIMESTAMPTZ",
            date: "DATE",
            Decimal: "NUMERIC",
            bool: "BOOLEAN",
            int: "BIGINT",
            str: "TEXT",
        }.get(hint)
        if sql_type is None:
            sql_type = (
                "TEXT"
                if isinstance(hint, type) and issubclass(hint, Enum)
                else ("TEXT" if get_origin(hint) is Literal else "JSONB")
            )
        result[item.name] = (sql_type, nullable)
    return result


def driver():
    try:
        import psycopg
    except ImportError:
        raise StorageBusyError("POSTGRES_DRIVER", "Установите requirements-postgres.in.") from None
    return psycopg


@contextmanager
def connection(dsn, *, lock=None, shared=False):
    pg = driver()
    try:
        with pg.connect(dsn, connect_timeout=5) as db:
            db.execute("SET LOCAL statement_timeout = '30s'")
            db.execute("SET LOCAL lock_timeout = '10s'")
            if lock is not None:
                function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
                db.execute(f"SELECT {function}(%s)", (lock,))
            yield db
    except pg.Error as exc:
        error = StorageBusyError(
            "POSTGRES_UNAVAILABLE",
            "Операция PostgreSQL не выполнена. Проверьте подключение и схему.",
        )
        error.add_note(
            f"SQLSTATE={exc.sqlstate}; table={exc.diag.table_name}; "
            f"column={exc.diag.column_name}; constraint={exc.diag.constraint_name}"
        )
        raise error from None


def json_value(value):
    if isinstance(value, UUID | Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    return value


def read_records(db, collection):
    columns = list(column_types(collection))
    rows = db.execute(
        f"SELECT {','.join(chr(34) + c + chr(34) for c in columns)} "
        f"FROM {table_for(collection)} ORDER BY _position,id"
    ).fetchall()
    omitted_nulls = {item.name for item in fields(MODELS[collection]) if item.default is None}
    return [
        {
            key: json_value(value)
            for key, value in zip(columns, row, strict=True)
            if value is not None or key not in omitted_nulls
        }
        for row in rows
    ]


def upsert_records(db, collection, records, previous=()):
    from psycopg.types.json import Jsonb

    columns = column_types(collection)
    defaults = {
        item.name: item.default
        for item in fields(MODELS[collection])
        if item.default is not MISSING
    }
    prior = {row["id"]: (index, row) for index, row in enumerate(previous)}
    names = [*columns, "_position"]
    quoted = ",".join(f'"{name}"' for name in names)
    updates = ",".join(f'"{name}"=EXCLUDED."{name}"' for name in names if name != "id")
    statement = (
        f"INSERT INTO {table_for(collection)} ({quoted}) VALUES "
        f"({','.join(['%s'] * len(names))}) ON CONFLICT(id) DO UPDATE SET {updates}"
    )

    def parameters_for(row, index):
        parameters = [
            Jsonb(row.get(name, defaults.get(name)))
            if sql_type == "JSONB"
            else row.get(name, defaults.get(name))
            for name, (sql_type, _) in columns.items()
        ]
        return (*parameters, index)

    if records and not previous:
        with (
            db.cursor() as cursor,
            cursor.copy(f"COPY {table_for(collection)} ({quoted}) FROM STDIN") as copier,
        ):
            for index, row in enumerate(records):
                copier.write_row(parameters_for(row, index))
        return
    values = []
    for index, row in enumerate(records):
        if prior.get(row["id"]) == (index, row):
            continue
        values.append(parameters_for(row, index))
    if values:
        with db.cursor() as cursor:
            cursor.executemany(statement, values)
    removed = set(prior) - {row["id"] for row in records}
    if removed:
        db.execute(
            f"DELETE FROM {table_for(collection)} WHERE id=ANY(%s::uuid[])", (list(removed),)
        )


def migrate_database(dsn, kind):
    folder = Path(__file__).with_name("migrations") / kind
    with connection(dsn, lock=169170220) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS public.postcode_migrations "
            "(version TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ "
            "NOT NULL DEFAULT now())"
        )
        from hashlib import sha256

        for path in sorted(folder.glob("*.up.sql")):
            content = path.read_text(encoding="utf-8")
            checksum = sha256(content.encode()).hexdigest()
            saved = db.execute(
                "SELECT checksum FROM public.postcode_migrations WHERE version=%s", (path.name,)
            ).fetchone()
            if saved:
                if saved[0] != checksum:
                    raise ValueError("Контрольная сумма применённой миграции изменилась.")
                continue
            db.execute(content)
            db.execute(
                "INSERT INTO public.postcode_migrations(version,checksum) VALUES(%s,%s)",
                (path.name, checksum),
            )


def encode_json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=json_value).encode()
