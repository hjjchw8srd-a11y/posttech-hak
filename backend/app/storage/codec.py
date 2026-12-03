import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any
from uuid import UUID

from app.domain.clock import ensure_utc, format_utc_datetime, parse_utc_datetime
from app.domain.common import (
    AnalyticKind,
    AuditRecord,
    BranchRecord,
    BranchTypeRecord,
    ContractorRecord,
    CustomFieldEntityType,
    CustomFieldRecord,
    CustomFieldValueRecord,
    CustomFieldValueType,
    EngineeringRecord,
    EquipmentRecord,
    EquipmentTypeRecord,
    HeatingKind,
    IdempotencyRecord,
    ImportPreviewRecord,
    ImportPreviewState,
    LegacyRoleCode,
    MaintenanceLogRecord,
    MaintenanceTypeRecord,
    MediaRecord,
    MeterRecord,
    MonthlyReceiptRecord,
    NetworkRecord,
    NotificationKind,
    NotificationRecord,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    ResourceUnit,
    RoleCode,
    RoleRecord,
    ScheduleItem,
    ServiceRequestRecord,
    SessionRecord,
    SettlementRecord,
    StorageCorruptedError,
    TariffRecord,
    TaskRecord,
    TaskStatus,
    UserRecord,
    VisitorRecord,
    freeze_mapping,
    thaw_value,
)
from app.domain.equipment_energy import EnergyRevision

DECIMAL_PATTERN = re.compile(r"^-?[0-9]+(\.[0-9]{1,6})?$")

COLLECTION_NAMES = (
    "roles",
    "users",
    "regions",
    "settlements",
    "branch_types",
    "equipment_types",
    "resource_types",
    "maintenance_types",
    "contractors",
    "branches",
    "equipment",
    "meters",
    "meter_readings",
    "tariffs",
    "visitor_statistics",
    "maintenance_tasks",
    "maintenance_logs",
    "custom_field_definitions",
    "custom_field_values",
    "notifications",
    "audit_logs",
    "sessions",
    "import_previews",
    "idempotency_records",
    "media",
    "monthly_receipts",
    "service_requests",
    "engineering_records",
)


def format_decimal_str(value: Decimal) -> str:
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered == "-0":
        rendered = "0"
    if not DECIMAL_PATTERN.match(rendered):
        raise ValueError(f"Decimal exceeds allowed scale or format: {rendered}")
    return rendered


def parse_decimal(raw: Any, field_name: str) -> Decimal:
    if isinstance(raw, Decimal) and raw.is_finite() and -6 <= raw.as_tuple().exponent <= 0:
        return raw
    if not isinstance(raw, str) or not DECIMAL_PATTERN.match(raw):
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректное Decimal-поле {field_name}.")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Некорректное Decimal-поле {field_name}."
        ) from exc


def parse_uuid(raw: Any, field_name: str) -> UUID:
    if not isinstance(raw, str):
        if isinstance(raw, UUID):
            return raw
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректный UUID в поле {field_name}.")
    try:
        return UUID(raw)
    except ValueError as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Некорректный UUID в поле {field_name}."
        ) from exc


def parse_optional_uuid(raw: Any, field_name: str) -> UUID | None:
    if raw is None:
        return None
    return parse_uuid(raw, field_name)


def parse_dt(raw: Any, field_name: str) -> datetime:
    try:
        if isinstance(raw, str):
            return parse_utc_datetime(raw)
        if isinstance(raw, datetime):
            return ensure_utc(raw)
    except ValueError as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Некорректная дата-время {field_name}."
        ) from exc
    raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректная дата-время {field_name}.")


def parse_optional_dt(raw: Any, field_name: str) -> datetime | None:
    if raw is None:
        return None
    return parse_dt(raw, field_name)


def parse_date(raw: Any, field_name: str) -> date:
    if not isinstance(raw, str):
        if type(raw) is date:
            return raw
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректная дата {field_name}.")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Некорректная дата {field_name}."
        ) from exc


def parse_optional_date(raw: Any, field_name: str) -> date | None:
    if raw is None:
        return None
    return parse_date(raw, field_name)


def parse_int(raw: Any, field_name: str, *, minimum: int = 0) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < minimum:
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректное целое поле {field_name}.")
    return raw


def parse_str(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str):
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректная строка {field_name}.")
    return raw


def parse_optional_str(raw: Any, field_name: str) -> str | None:
    if raw is None:
        return None
    return parse_str(raw, field_name)


def parse_bool(raw: Any, field_name: str) -> bool:
    if not isinstance(raw, bool):
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректный флаг {field_name}.")
    return raw


def parse_base_fields(
    item: Any, collection: str
) -> tuple[UUID, int, datetime, datetime, datetime | None]:
    if not isinstance(item, dict):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Ожидался объект в коллекции {collection}."
        )
    for required_key in ("id", "version", "created_at", "updated_at", "archived_at"):
        if required_key not in item:
            raise StorageCorruptedError(
                "STORAGE_CORRUPTED",
                f"Отсутствует обязательное поле {required_key} в коллекции {collection}.",
            )
    return (
        parse_uuid(item["id"], f"{collection}.id"),
        parse_int(item["version"], f"{collection}.version", minimum=1),
        parse_dt(item["created_at"], f"{collection}.created_at"),
        parse_dt(item["updated_at"], f"{collection}.updated_at"),
        parse_optional_dt(item["archived_at"], f"{collection}.archived_at"),
    )


def require_keys(
    item: dict[str, Any],
    expected: set[str],
    collection: str,
    *,
    optional: frozenset[str] = frozenset(),
) -> None:
    actual = set(item.keys())
    if not expected <= actual <= expected | optional:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED",
            f"Нарушена структура полей в коллекции {collection}.",
        )


def serialize_base(record: Any) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "version": record.version,
        "created_at": format_utc_datetime(record.created_at),
        "updated_at": format_utc_datetime(record.updated_at),
        "archived_at": format_utc_datetime(record.archived_at) if record.archived_at else None,
    }


def serialize_mapping_proxy(value: MappingProxyType[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return thaw_value(value)


def snapshot_to_dict(snapshot: ReadSnapshot) -> dict[str, Any]:
    return {
        "schema_version": snapshot.schema_version,
        "revision": snapshot.revision,
        "seed_version": snapshot.seed_version,
        "methodology_version": snapshot.methodology_version,
        "generated_at": format_utc_datetime(snapshot.generated_at),
        "is_demo": snapshot.is_demo,
        "collections": {
            "networks": [{"id": str(item.id), "name": item.name} for item in snapshot.networks],
            "roles": [
                {**serialize_base(item), "code": item.code.value, "name": item.name}
                for item in snapshot.roles
            ],
            "users": [
                {
                    **serialize_base(item),
                    "display_name": item.display_name,
                    "role_code": item.role_code.value,
                    "network_id": str(item.network_id) if item.network_id is not None else None,
                    "branch_ids": [str(branch_id) for branch_id in item.branch_ids],
                    "region_ids": [str(region_id) for region_id in item.region_ids],
                    "active": item.active,
                    "login": item.login,
                    "password_hash": item.password_hash,
                    "must_change_password": item.must_change_password,
                }
                for item in snapshot.users
            ],
            "regions": [
                {
                    **serialize_base(item),
                    "name": item.name,
                    "code": item.code,
                    "climate_zone": item.climate_zone,
                }
                for item in snapshot.regions
            ],
            "settlements": [
                {
                    **serialize_base(item),
                    "region_id": str(item.region_id),
                    "name": item.name,
                    "code": item.code,
                }
                for item in snapshot.settlements
            ],
            "branch_types": [
                {
                    **serialize_base(item),
                    "code": item.code,
                    "name": item.name,
                    "active": item.active,
                }
                for item in snapshot.branch_types
            ],
            "equipment_types": [
                {
                    **serialize_base(item),
                    "code": item.code,
                    "name": item.name,
                    "active": item.active,
                }
                for item in snapshot.equipment_types
            ],
            "resource_types": [
                {
                    **serialize_base(item),
                    "code": item.code,
                    "name": item.name,
                    "unit": item.unit.value,
                    "unit_label": item.unit_label,
                    "analytic_kind": item.analytic_kind.value,
                    "active": item.active,
                }
                for item in snapshot.resource_types
            ],
            "maintenance_types": [
                {
                    **serialize_base(item),
                    "code": item.code,
                    "name": item.name,
                    "active": item.active,
                    "default_interval_days": item.default_interval_days,
                }
                for item in snapshot.maintenance_types
            ],
            "contractors": [
                {
                    **serialize_base(item),
                    "name": item.name,
                    "contact_label": item.contact_label,
                }
                for item in snapshot.contractors
            ],
            "branches": [
                {
                    **serialize_base(item),
                    "postal_code": item.postal_code,
                    **(
                        {"dataset_code": item.dataset_code} if item.dataset_code is not None else {}
                    ),
                    "created_by_user_id": str(item.created_by_user_id)
                    if item.created_by_user_id is not None
                    else None,
                    "network_id": str(item.network_id) if item.network_id is not None else None,
                    "settlement_id": str(item.settlement_id),
                    "branch_type_id": str(item.branch_type_id),
                    "address": item.address,
                    "area_m2": format_decimal_str(item.area_m2),
                    **(
                        {"heated_area_m2": format_decimal_str(item.heated_area_m2)}
                        if item.heated_area_m2 is not None
                        else {}
                    ),
                    **({"placement_type": item.placement_type} if item.placement_type else {}),
                    "floors": item.floors,
                    "weekly_open_hours": format_decimal_str(item.weekly_open_hours),
                    "timezone": item.timezone,
                    "schedule": [
                        {"weekday": s.weekday, "open": s.open, "close": s.close}
                        for s in item.schedule
                    ],
                    "responsible_user_ids": [str(uid) for uid in item.responsible_user_ids],
                    "heating_kind": item.heating_kind.value,
                    "photo_ids": [str(pid) for pid in item.photo_ids],
                }
                for item in snapshot.branches
            ],
            "equipment": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "name": item.name,
                    "equipment_type_id": str(item.equipment_type_id),
                    "serial_number": item.serial_number,
                    "installed_on": item.installed_on.isoformat() if item.installed_on else None,
                    **(
                        {
                            "energy_history": [
                                rev.model_dump(mode="json") for rev in item.energy_history
                            ]
                        }
                        if item.energy_history
                        else {}
                    ),
                    **(
                        {"replaces_equipment_id": str(item.replaces_equipment_id)}
                        if item.replaces_equipment_id
                        else {}
                    ),
                }
                for item in snapshot.equipment
            ],
            "meters": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "resource_type_id": str(item.resource_type_id),
                    "serial_number": item.serial_number,
                    "multiplier": format_decimal_str(item.multiplier),
                    "installed_at": format_utc_datetime(item.installed_at),
                    "retired_at": format_utc_datetime(item.retired_at) if item.retired_at else None,
                    "initial_value": format_decimal_str(item.initial_value),
                    "replacement_of_id": (
                        str(item.replacement_of_id) if item.replacement_of_id else None
                    ),
                    "equipment_id": str(item.equipment_id) if item.equipment_id else None,
                }
                for item in snapshot.meters
            ],
            "meter_readings": [
                {
                    **serialize_base(item),
                    "meter_id": str(item.meter_id),
                    "measured_at": format_utc_datetime(item.measured_at),
                    "value": format_decimal_str(item.value),
                    "source": item.source.value,
                    "quality": item.quality.value,
                }
                for item in snapshot.meter_readings
            ],
            "tariffs": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "resource_type_id": str(item.resource_type_id),
                    "valid_from": format_utc_datetime(item.valid_from),
                    "valid_to": format_utc_datetime(item.valid_to) if item.valid_to else None,
                    "price_per_unit": format_decimal_str(item.price_per_unit),
                    "currency": item.currency,
                    **(
                        {"fixed_monthly_rub": format_decimal_str(item.fixed_monthly_rub)}
                        if item.fixed_monthly_rub
                        else {}
                    ),
                }
                for item in snapshot.tariffs
            ],
            "visitor_statistics": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "month": item.month,
                    "visitors": item.visitors,
                }
                for item in snapshot.visitor_statistics
            ],
            "service_requests": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "author_id": str(item.author_id),
                    "title": item.title,
                    "equipment_id": str(item.equipment_id) if item.equipment_id else None,
                    "data": thaw_value(item.data),
                }
                for item in snapshot.service_requests
            ],
            "engineering_records": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "author_id": str(item.author_id),
                    "kind": item.kind,
                    "data": thaw_value(item.data),
                }
                for item in snapshot.engineering_records
            ],
            "maintenance_tasks": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "maintenance_type_id": str(item.maintenance_type_id),
                    "title": item.title,
                    "assigned_user_id": str(item.assigned_user_id),
                    "contractor_id": str(item.contractor_id) if item.contractor_id else None,
                    "due_at": format_utc_datetime(item.due_at),
                    "status": item.status.value,
                    "recurrence_days": item.recurrence_days,
                    "series_id": str(item.series_id) if item.series_id else None,
                    "occurrence_date": item.occurrence_date.isoformat(),
                }
                for item in snapshot.maintenance_tasks
            ],
            "maintenance_logs": [
                {
                    **serialize_base(item),
                    "task_id": str(item.task_id),
                    "performed_at": format_utc_datetime(item.performed_at),
                    "author_user_id": str(item.author_user_id),
                    "note": item.note,
                    "outcome": item.outcome,
                }
                for item in snapshot.maintenance_logs
            ],
            "custom_field_definitions": [
                {
                    **serialize_base(item),
                    "entity_type": item.entity_type.value,
                    "key": item.key,
                    "label": item.label,
                    "value_type": item.value_type.value,
                    "required": item.required,
                    "active": item.active,
                }
                for item in snapshot.custom_field_definitions
            ],
            "custom_field_values": [
                {
                    **serialize_base(item),
                    "definition_id": str(item.definition_id),
                    "entity_id": str(item.entity_id),
                    "value": item.value,
                }
                for item in snapshot.custom_field_values
            ],
            "notifications": [
                {
                    **serialize_base(item),
                    "recipient_id": str(item.recipient_id),
                    "task_id": str(item.task_id),
                    "occurrence_date": item.occurrence_date.isoformat(),
                    "kind": item.kind.value,
                    "read_at": format_utc_datetime(item.read_at) if item.read_at else None,
                }
                for item in snapshot.notifications
            ],
            "audit_logs": [
                {
                    **serialize_base(item),
                    "actor_id": str(item.actor_id),
                    "action": item.action,
                    "entity_type": item.entity_type,
                    "entity_id": str(item.entity_id),
                    "before": serialize_mapping_proxy(item.before),
                    "after": serialize_mapping_proxy(item.after),
                    "request_id": str(item.request_id),
                    "timestamp": format_utc_datetime(item.timestamp),
                }
                for item in snapshot.audit_logs
            ],
            "sessions": [
                {
                    **serialize_base(item),
                    "token_hash": item.token_hash,
                    "password_verified": item.password_verified,
                    "user_id": str(item.user_id),
                    "expires_at": format_utc_datetime(item.expires_at),
                    "revoked_at": format_utc_datetime(item.revoked_at) if item.revoked_at else None,
                }
                for item in snapshot.sessions
            ],
            "import_previews": [
                {
                    **serialize_base(item),
                    "owner_id": str(item.owner_id),
                    "scope_revision": item.scope_revision,
                    "file_hash": item.file_hash,
                    "normalized_rows": [thaw_value(row) for row in item.normalized_rows],
                    "errors": [thaw_value(err) for err in item.errors],
                    "expires_at": format_utc_datetime(item.expires_at),
                    "state": item.state.value,
                    "result": serialize_mapping_proxy(item.result),
                }
                for item in snapshot.import_previews
            ],
            "idempotency_records": [
                {
                    **serialize_base(item),
                    "principal_id": str(item.principal_id),
                    "route": item.route,
                    "key": item.key,
                    "request_hash": item.request_hash,
                    "status_code": item.status_code,
                    "response": thaw_value(item.response),
                    "expires_at": format_utc_datetime(item.expires_at),
                }
                for item in snapshot.idempotency_records
            ],
            "monthly_receipts": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "resource_type_id": str(item.resource_type_id),
                    "month": item.month,
                    "quantity": (
                        None if item.quantity is None else format_decimal_str(item.quantity)
                    ),
                    "cost_rub": (
                        None if item.cost_rub is None else format_decimal_str(item.cost_rub)
                    ),
                }
                for item in snapshot.monthly_receipts
            ],
            "media": [
                {
                    **serialize_base(item),
                    "branch_id": str(item.branch_id),
                    "filename": item.filename,
                    "mime": item.mime,
                    "size": item.size,
                    "sha256": item.sha256,
                }
                for item in snapshot.media
            ],
        },
    }


def encode_snapshot_bytes(snapshot: ReadSnapshot) -> bytes:
    payload = snapshot_to_dict(snapshot)
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    return text.encode("utf-8")


def parse_enum(enum_cls: Any, raw: Any, field_name: str) -> Any:
    if not isinstance(raw, str):
        raise StorageCorruptedError("STORAGE_CORRUPTED", f"Некорректный enum {field_name}.")
    try:
        return enum_cls(raw)
    except ValueError as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Недопустимое значение enum {field_name}."
        ) from exc


def decode_snapshot_bytes(raw_bytes: bytes) -> ReadSnapshot:
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED",
            "Файл снимка состояния повреждён (невалидный JSON UTF-8).",
        ) from exc
    return decode_snapshot(payload)


def decode_snapshot(payload: object) -> ReadSnapshot:
    if not isinstance(payload, dict):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", "Корневой узел снимка должен быть объектом."
        )

    expected_root = {
        "schema_version",
        "revision",
        "seed_version",
        "methodology_version",
        "generated_at",
        "is_demo",
        "collections",
    }
    if set(payload.keys()) != expected_root:
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Нарушена корневая схема снимка.")

    schema_version = parse_int(payload["schema_version"], "schema_version", minimum=1)
    if schema_version != 1:
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", f"Неподдерживаемая версия схемы снимка: {schema_version}."
        )

    revision = parse_int(payload["revision"], "revision", minimum=0)
    seed_version = parse_int(payload["seed_version"], "seed_version", minimum=1)
    methodology_version = parse_str(payload["methodology_version"], "methodology_version")
    generated_at = parse_dt(payload["generated_at"], "generated_at")
    is_demo = parse_bool(payload["is_demo"], "is_demo")

    collections = payload["collections"]
    if not isinstance(collections, dict):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", "Набор коллекций снимка не соответствует модели данных."
        )
    require_keys(
        collections,
        set(COLLECTION_NAMES) - {"monthly_receipts", "service_requests", "engineering_records"},
        "collections",
        optional=frozenset(
            {"networks", "monthly_receipts", "service_requests", "engineering_records"}
        ),
    )
    for name in collections:
        if not isinstance(collections[name], list):
            raise StorageCorruptedError(
                "STORAGE_CORRUPTED", f"Коллекция {name} должна быть массивом."
            )

    networks = tuple(_decode_network(item) for item in collections.get("networks", ()))
    roles = tuple(_decode_role(item) for item in collections["roles"])
    users = tuple(_decode_user(item) for item in collections["users"])
    regions = tuple(_decode_region(item) for item in collections["regions"])
    settlements = tuple(_decode_settlement(item) for item in collections["settlements"])
    branch_types = tuple(
        _decode_active_catalog(item, "branch_types", BranchTypeRecord)
        for item in collections["branch_types"]
    )
    equipment_types = tuple(
        _decode_active_catalog(item, "equipment_types", EquipmentTypeRecord)
        for item in collections["equipment_types"]
    )
    resource_types = tuple(_decode_resource_type(item) for item in collections["resource_types"])
    maintenance_types = tuple(
        _decode_maintenance_type(item) for item in collections["maintenance_types"]
    )
    contractors = tuple(_decode_contractor(item) for item in collections["contractors"])
    branches = tuple(_decode_branch(item) for item in collections["branches"])
    equipment = tuple(_decode_equipment(item) for item in collections["equipment"])
    meters = tuple(_decode_meter(item) for item in collections["meters"])
    meter_readings = tuple(_decode_reading(item) for item in collections["meter_readings"])
    tariffs = tuple(_decode_tariff(item) for item in collections["tariffs"])
    visitor_statistics = tuple(_decode_visitor(item) for item in collections["visitor_statistics"])
    maintenance_tasks = tuple(_decode_task(item) for item in collections["maintenance_tasks"])
    maintenance_logs = tuple(
        _decode_maintenance_log(item) for item in collections["maintenance_logs"]
    )
    custom_field_definitions = tuple(
        _decode_custom_field(item) for item in collections["custom_field_definitions"]
    )
    custom_field_values = tuple(
        _decode_custom_field_value(item) for item in collections["custom_field_values"]
    )
    notifications = tuple(_decode_notification(item) for item in collections["notifications"])
    audit_logs = tuple(_decode_audit(item) for item in collections["audit_logs"])
    sessions = tuple(_decode_session(item) for item in collections["sessions"])
    import_previews = tuple(_decode_import_preview(item) for item in collections["import_previews"])
    idempotency_records = tuple(
        _decode_idempotency(item) for item in collections["idempotency_records"]
    )
    media = tuple(_decode_media(item) for item in collections["media"])
    receipts = tuple(
        _decode_monthly_receipt(item) for item in collections.get("monthly_receipts", ())
    )

    return ReadSnapshot(
        schema_version=schema_version,
        revision=revision,
        seed_version=seed_version,
        methodology_version=methodology_version,
        generated_at=generated_at,
        is_demo=is_demo,
        roles=roles,
        networks=networks,
        users=users,
        regions=regions,
        settlements=settlements,
        branch_types=branch_types,
        equipment_types=equipment_types,
        resource_types=resource_types,
        maintenance_types=maintenance_types,
        contractors=contractors,
        branches=branches,
        equipment=equipment,
        meters=meters,
        meter_readings=meter_readings,
        tariffs=tariffs,
        visitor_statistics=visitor_statistics,
        service_requests=tuple(
            _decode_service_request(item) for item in collections.get("service_requests", ())
        ),
        engineering_records=tuple(
            _decode_engineering_record(item) for item in collections.get("engineering_records", ())
        ),
        maintenance_tasks=maintenance_tasks,
        maintenance_logs=maintenance_logs,
        custom_field_definitions=custom_field_definitions,
        custom_field_values=custom_field_values,
        notifications=notifications,
        audit_logs=audit_logs,
        sessions=sessions,
        import_previews=import_previews,
        idempotency_records=idempotency_records,
        media=media,
        monthly_receipts=receipts,
    )


def _decode_monthly_receipt(item: Any) -> MonthlyReceiptRecord:
    collection = "monthly_receipts"
    record_id, version, created_at, updated_at, archived_at = parse_base_fields(item, collection)
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "resource_type_id",
            "month",
            "quantity",
            "cost_rub",
        },
        collection,
    )
    return MonthlyReceiptRecord(
        id=record_id,
        version=version,
        created_at=created_at,
        updated_at=updated_at,
        archived_at=archived_at,
        branch_id=parse_uuid(item["branch_id"], f"{collection}.branch_id"),
        resource_type_id=parse_uuid(item["resource_type_id"], f"{collection}.resource_type_id"),
        month=parse_str(item["month"], f"{collection}.month"),
        quantity=(
            None
            if item["quantity"] is None
            else parse_decimal(item["quantity"], f"{collection}.quantity")
        ),
        cost_rub=(
            None
            if item["cost_rub"] is None
            else parse_decimal(item["cost_rub"], f"{collection}.cost_rub")
        ),
    )


def _decode_network(item: Any) -> NetworkRecord:
    if not isinstance(item, dict):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Запись о сети должна быть объектом.")
    require_keys(item, {"id", "name"}, "networks")
    return NetworkRecord(
        parse_uuid(item["id"], "networks.id"), parse_str(item["name"], "networks.name")
    )


def _parse_stored_role(value: Any, field: str) -> RoleCode | LegacyRoleCode:
    text = parse_str(value, field)
    if text in RoleCode:
        return RoleCode(text)
    return parse_enum(LegacyRoleCode, text, field)


def _parse_network_id(item: dict[str, Any], collection: str) -> UUID | None:
    raw = item.get("network_id")
    return parse_uuid(raw, f"{collection}.network_id") if raw is not None else None


def _decode_role(item: Any) -> RoleRecord:
    base = parse_base_fields(item, "roles")
    require_keys(
        item, {"id", "version", "created_at", "updated_at", "archived_at", "code", "name"}, "roles"
    )
    return RoleRecord(
        *base,
        code=_parse_stored_role(item["code"], "roles.code"),
        name=parse_str(item["name"], "roles.name"),
    )


def _decode_user(item: Any) -> UserRecord:
    base = parse_base_fields(item, "users")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "display_name",
            "role_code",
            "branch_ids",
            "region_ids",
            "active",
        },
        "users",
        optional=frozenset({"network_id", "login", "password_hash", "must_change_password"}),
    )
    raw_branches = item["branch_ids"]
    raw_regions = item["region_ids"]
    if not isinstance(raw_branches, list) or not isinstance(raw_regions, list):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректные списки scope пользователя.")
    return UserRecord(
        *base,
        display_name=parse_str(item["display_name"], "users.display_name"),
        role_code=_parse_stored_role(item["role_code"], "users.role_code"),
        network_id=_parse_network_id(item, "users"),
        branch_ids=tuple(parse_uuid(bid, "users.branch_ids") for bid in raw_branches),
        region_ids=tuple(parse_uuid(rid, "users.region_ids") for rid in raw_regions),
        active=parse_bool(item["active"], "users.active"),
        login=(parse_str(item["login"], "users.login") if item.get("login") is not None else None),
        password_hash=(
            parse_str(item["password_hash"], "users.password_hash")
            if item.get("password_hash") is not None else None
        ),
        must_change_password=parse_bool(
            item.get("must_change_password", False), "users.must_change_password"
        ),
    )


def _decode_region(item: Any) -> RegionRecord:
    base = parse_base_fields(item, "regions")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "name",
            "code",
            "climate_zone",
        },
        "regions",
    )
    return RegionRecord(
        *base,
        name=parse_str(item["name"], "regions.name"),
        code=parse_str(item["code"], "regions.code"),
        climate_zone=parse_str(item["climate_zone"], "regions.climate_zone"),
    )


def _decode_settlement(item: Any) -> SettlementRecord:
    base = parse_base_fields(item, "settlements")
    require_keys(
        item,
        {"id", "version", "created_at", "updated_at", "archived_at", "region_id", "name", "code"},
        "settlements",
    )
    return SettlementRecord(
        *base,
        region_id=parse_uuid(item["region_id"], "settlements.region_id"),
        name=parse_str(item["name"], "settlements.name"),
        code=parse_str(item["code"], "settlements.code"),
    )


def _decode_active_catalog(item: Any, collection: str, cls: Any) -> Any:
    base = parse_base_fields(item, collection)
    require_keys(
        item,
        {"id", "version", "created_at", "updated_at", "archived_at", "code", "name", "active"},
        collection,
    )
    return cls(
        *base,
        code=parse_str(item["code"], f"{collection}.code"),
        name=parse_str(item["name"], f"{collection}.name"),
        active=parse_bool(item["active"], f"{collection}.active"),
    )


def _decode_resource_type(item: Any) -> ResourceTypeRecord:
    base = parse_base_fields(item, "resource_types")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "code",
            "name",
            "unit",
            "unit_label",
            "analytic_kind",
            "active",
        },
        "resource_types",
    )
    return ResourceTypeRecord(
        *base,
        code=parse_str(item["code"], "resource_types.code"),
        name=parse_str(item["name"], "resource_types.name"),
        unit=parse_enum(ResourceUnit, item["unit"], "resource_types.unit"),
        unit_label=parse_str(item["unit_label"], "resource_types.unit_label"),
        analytic_kind=parse_enum(
            AnalyticKind, item["analytic_kind"], "resource_types.analytic_kind"
        ),
        active=parse_bool(item["active"], "resource_types.active"),
    )


def _decode_maintenance_type(item: Any) -> MaintenanceTypeRecord:
    base = parse_base_fields(item, "maintenance_types")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "code",
            "name",
            "active",
            "default_interval_days",
        },
        "maintenance_types",
    )
    raw_interval = item["default_interval_days"]
    interval = (
        None
        if raw_interval is None
        else parse_int(raw_interval, "maintenance_types.default_interval_days", minimum=1)
    )
    return MaintenanceTypeRecord(
        *base,
        code=parse_str(item["code"], "maintenance_types.code"),
        name=parse_str(item["name"], "maintenance_types.name"),
        active=parse_bool(item["active"], "maintenance_types.active"),
        default_interval_days=interval,
    )


def _decode_contractor(item: Any) -> ContractorRecord:
    base = parse_base_fields(item, "contractors")
    require_keys(
        item,
        {"id", "version", "created_at", "updated_at", "archived_at", "name", "contact_label"},
        "contractors",
    )
    return ContractorRecord(
        *base,
        name=parse_str(item["name"], "contractors.name"),
        contact_label=parse_optional_str(item["contact_label"], "contractors.contact_label"),
    )


def _decode_branch(item: Any) -> BranchRecord:
    base = parse_base_fields(item, "branches")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "postal_code",
            "settlement_id",
            "branch_type_id",
            "address",
            "area_m2",
            "floors",
            "weekly_open_hours",
            "timezone",
            "schedule",
            "responsible_user_ids",
            "heating_kind",
            "photo_ids",
        },
        "branches",
        optional=frozenset(
            {
                "network_id",
                "dataset_code",
                "heated_area_m2",
                "placement_type",
                "created_by_user_id",
            }
        ),
    )
    raw_schedule = item["schedule"]
    raw_resp = item["responsible_user_ids"]
    raw_photos = item["photo_ids"]
    if (
        not isinstance(raw_schedule, list)
        or not isinstance(raw_resp, list)
        or not isinstance(raw_photos, list)
    ):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректные списки в branches.")
    schedule_items = []
    for sched in raw_schedule:
        if not isinstance(sched, dict) or set(sched.keys()) != {"weekday", "open", "close"}:
            raise StorageCorruptedError(
                "STORAGE_CORRUPTED", "Некорректный элемент расписания branch."
            )
        schedule_items.append(
            ScheduleItem(
                weekday=parse_int(sched["weekday"], "branches.schedule.weekday", minimum=1),
                open=parse_str(sched["open"], "branches.schedule.open"),
                close=parse_str(sched["close"], "branches.schedule.close"),
            )
        )
    return BranchRecord(
        *base,
        postal_code=parse_str(item["postal_code"], "branches.postal_code"),
        dataset_code=parse_optional_str(item.get("dataset_code"), "branches.dataset_code"),
        created_by_user_id=(
            parse_uuid(item["created_by_user_id"], "branches.created_by_user_id")
            if item.get("created_by_user_id") is not None
            else None
        ),
        network_id=_parse_network_id(item, "branches"),
        settlement_id=parse_uuid(item["settlement_id"], "branches.settlement_id"),
        branch_type_id=parse_uuid(item["branch_type_id"], "branches.branch_type_id"),
        address=parse_str(item["address"], "branches.address"),
        area_m2=parse_decimal(item["area_m2"], "branches.area_m2"),
        heated_area_m2=(
            parse_decimal(item["heated_area_m2"], "branches.heated_area_m2")
            if "heated_area_m2" in item
            else None
        ),
        placement_type=parse_optional_str(item.get("placement_type"), "branches.placement_type"),
        floors=parse_int(item["floors"], "branches.floors", minimum=1),
        weekly_open_hours=parse_decimal(item["weekly_open_hours"], "branches.weekly_open_hours"),
        timezone=parse_str(item["timezone"], "branches.timezone"),
        schedule=tuple(schedule_items),
        responsible_user_ids=tuple(
            parse_uuid(uid, "branches.responsible_user_ids") for uid in raw_resp
        ),
        heating_kind=parse_enum(HeatingKind, item["heating_kind"], "branches.heating_kind"),
        photo_ids=tuple(parse_uuid(pid, "branches.photo_ids") for pid in raw_photos),
    )


def _decode_equipment(item: Any) -> EquipmentRecord:
    base = parse_base_fields(item, "equipment")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "name",
            "equipment_type_id",
            "serial_number",
            "installed_on",
        },
        "equipment",
        optional=frozenset({"energy_history", "replaces_equipment_id"}),
    )
    return EquipmentRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "equipment.branch_id"),
        name=parse_str(item["name"], "equipment.name"),
        equipment_type_id=parse_uuid(item["equipment_type_id"], "equipment.equipment_type_id"),
        serial_number=parse_optional_str(item["serial_number"], "equipment.serial_number"),
        installed_on=parse_optional_date(item["installed_on"], "equipment.installed_on"),
        energy_history=tuple(
            EnergyRevision.model_validate(rev) for rev in item.get("energy_history", ())
        ),
        replaces_equipment_id=parse_optional_uuid(
            item.get("replaces_equipment_id"), "equipment.replaces_equipment_id"
        ),
    )


def _decode_meter(item: Any) -> MeterRecord:
    base = parse_base_fields(item, "meters")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "resource_type_id",
            "serial_number",
            "multiplier",
            "installed_at",
            "retired_at",
            "initial_value",
            "replacement_of_id",
            "equipment_id",
        },
        "meters",
    )
    return MeterRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "meters.branch_id"),
        resource_type_id=parse_uuid(item["resource_type_id"], "meters.resource_type_id"),
        serial_number=parse_optional_str(item["serial_number"], "meters.serial_number"),
        multiplier=parse_decimal(item["multiplier"], "meters.multiplier"),
        installed_at=parse_dt(item["installed_at"], "meters.installed_at"),
        retired_at=parse_optional_dt(item["retired_at"], "meters.retired_at"),
        initial_value=parse_decimal(item["initial_value"], "meters.initial_value"),
        replacement_of_id=parse_optional_uuid(
            item["replacement_of_id"], "meters.replacement_of_id"
        ),
        equipment_id=parse_optional_uuid(item["equipment_id"], "meters.equipment_id"),
    )


def _decode_reading(item: Any) -> ReadingRecord:
    base = parse_base_fields(item, "meter_readings")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "meter_id",
            "measured_at",
            "value",
            "source",
            "quality",
        },
        "meter_readings",
    )
    return ReadingRecord(
        *base,
        meter_id=parse_uuid(item["meter_id"], "meter_readings.meter_id"),
        measured_at=parse_dt(item["measured_at"], "meter_readings.measured_at"),
        value=parse_decimal(item["value"], "meter_readings.value"),
        source=parse_enum(ReadingSource, item["source"], "meter_readings.source"),
        quality=parse_enum(ReadingQuality, item["quality"], "meter_readings.quality"),
    )


def _decode_tariff(item: Any) -> TariffRecord:
    base = parse_base_fields(item, "tariffs")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "resource_type_id",
            "valid_from",
            "valid_to",
            "price_per_unit",
            "currency",
        },
        "tariffs",
        optional=frozenset({"fixed_monthly_rub"}),
    )
    currency = parse_str(item["currency"], "tariffs.currency")
    if currency != "RUB":
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Недопустимая валюта тарифа.")
    return TariffRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "tariffs.branch_id"),
        resource_type_id=parse_uuid(item["resource_type_id"], "tariffs.resource_type_id"),
        valid_from=parse_dt(item["valid_from"], "tariffs.valid_from"),
        valid_to=parse_optional_dt(item["valid_to"], "tariffs.valid_to"),
        price_per_unit=parse_decimal(item["price_per_unit"], "tariffs.price_per_unit"),
        currency="RUB",
        fixed_monthly_rub=parse_decimal(
            item.get("fixed_monthly_rub", "0"), "tariffs.fixed_monthly_rub"
        ),
    )


def _decode_visitor(item: Any) -> VisitorRecord:
    base = parse_base_fields(item, "visitor_statistics")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "month",
            "visitors",
        },
        "visitor_statistics",
    )
    return VisitorRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "visitor_statistics.branch_id"),
        month=parse_str(item["month"], "visitor_statistics.month"),
        visitors=parse_int(item["visitors"], "visitor_statistics.visitors", minimum=0),
    )


def _decode_task(item: Any) -> TaskRecord:
    base = parse_base_fields(item, "maintenance_tasks")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "maintenance_type_id",
            "title",
            "assigned_user_id",
            "contractor_id",
            "due_at",
            "status",
            "recurrence_days",
            "series_id",
            "occurrence_date",
        },
        "maintenance_tasks",
    )
    raw_rec = item["recurrence_days"]
    recurrence_days = (
        None
        if raw_rec is None
        else parse_int(raw_rec, "maintenance_tasks.recurrence_days", minimum=1)
    )
    return TaskRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "maintenance_tasks.branch_id"),
        maintenance_type_id=parse_uuid(
            item["maintenance_type_id"], "maintenance_tasks.maintenance_type_id"
        ),
        title=parse_str(item["title"], "maintenance_tasks.title"),
        assigned_user_id=parse_uuid(item["assigned_user_id"], "maintenance_tasks.assigned_user_id"),
        contractor_id=parse_optional_uuid(item["contractor_id"], "maintenance_tasks.contractor_id"),
        due_at=parse_dt(item["due_at"], "maintenance_tasks.due_at"),
        status=parse_enum(TaskStatus, item["status"], "maintenance_tasks.status"),
        recurrence_days=recurrence_days,
        series_id=parse_optional_uuid(item["series_id"], "maintenance_tasks.series_id"),
        occurrence_date=parse_date(item["occurrence_date"], "maintenance_tasks.occurrence_date"),
    )


def _decode_maintenance_log(item: Any) -> MaintenanceLogRecord:
    base = parse_base_fields(item, "maintenance_logs")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "task_id",
            "performed_at",
            "author_user_id",
            "note",
            "outcome",
        },
        "maintenance_logs",
    )
    return MaintenanceLogRecord(
        *base,
        task_id=parse_uuid(item["task_id"], "maintenance_logs.task_id"),
        performed_at=parse_dt(item["performed_at"], "maintenance_logs.performed_at"),
        author_user_id=parse_uuid(item["author_user_id"], "maintenance_logs.author_user_id"),
        note=parse_str(item["note"], "maintenance_logs.note"),
        outcome=parse_str(item["outcome"], "maintenance_logs.outcome"),
    )


def _decode_custom_field(item: Any) -> CustomFieldRecord:
    base = parse_base_fields(item, "custom_field_definitions")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "entity_type",
            "key",
            "label",
            "value_type",
            "required",
            "active",
        },
        "custom_field_definitions",
    )
    return CustomFieldRecord(
        *base,
        entity_type=parse_enum(
            CustomFieldEntityType, item["entity_type"], "custom_field_definitions.entity_type"
        ),
        key=parse_str(item["key"], "custom_field_definitions.key"),
        label=parse_str(item["label"], "custom_field_definitions.label"),
        value_type=parse_enum(
            CustomFieldValueType, item["value_type"], "custom_field_definitions.value_type"
        ),
        required=parse_bool(item["required"], "custom_field_definitions.required"),
        active=parse_bool(item["active"], "custom_field_definitions.active"),
    )


def _decode_custom_field_value(item: Any) -> CustomFieldValueRecord:
    base = parse_base_fields(item, "custom_field_values")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "definition_id",
            "entity_id",
            "value",
        },
        "custom_field_values",
    )
    raw_value = item["value"]
    if raw_value is not None and not isinstance(raw_value, (str, bool)):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", "Некорректный тип значения custom_field_values."
        )
    return CustomFieldValueRecord(
        *base,
        definition_id=parse_uuid(item["definition_id"], "custom_field_values.definition_id"),
        entity_id=parse_uuid(item["entity_id"], "custom_field_values.entity_id"),
        value=raw_value,
    )


def _decode_notification(item: Any) -> NotificationRecord:
    base = parse_base_fields(item, "notifications")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "recipient_id",
            "task_id",
            "occurrence_date",
            "kind",
            "read_at",
        },
        "notifications",
    )
    return NotificationRecord(
        *base,
        recipient_id=parse_uuid(item["recipient_id"], "notifications.recipient_id"),
        task_id=parse_uuid(item["task_id"], "notifications.task_id"),
        occurrence_date=parse_date(item["occurrence_date"], "notifications.occurrence_date"),
        kind=parse_enum(NotificationKind, item["kind"], "notifications.kind"),
        read_at=parse_optional_dt(item["read_at"], "notifications.read_at"),
    )


def _decode_audit(item: Any) -> AuditRecord:
    base = parse_base_fields(item, "audit_logs")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "actor_id",
            "action",
            "entity_type",
            "entity_id",
            "before",
            "after",
            "request_id",
            "timestamp",
        },
        "audit_logs",
    )
    before = item["before"]
    after = item["after"]
    if (before is not None and not isinstance(before, dict)) or (
        after is not None and not isinstance(after, dict)
    ):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", "Некорректные поля before/after в audit_logs."
        )
    return AuditRecord(
        *base,
        actor_id=parse_uuid(item["actor_id"], "audit_logs.actor_id"),
        action=parse_str(item["action"], "audit_logs.action"),
        entity_type=parse_str(item["entity_type"], "audit_logs.entity_type"),
        entity_id=parse_uuid(item["entity_id"], "audit_logs.entity_id"),
        before=freeze_mapping(before),
        after=freeze_mapping(after),
        request_id=parse_uuid(item["request_id"], "audit_logs.request_id"),
        timestamp=parse_dt(item["timestamp"], "audit_logs.timestamp"),
    )


def _decode_session(item: Any) -> SessionRecord:
    base = parse_base_fields(item, "sessions")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "token_hash",
            "user_id",
            "expires_at",
            "revoked_at",
        },
        "sessions",
        optional=frozenset({"password_verified"}),
    )
    return SessionRecord(
        *base,
        token_hash=parse_str(item["token_hash"], "sessions.token_hash"),
        user_id=parse_uuid(item["user_id"], "sessions.user_id"),
        expires_at=parse_dt(item["expires_at"], "sessions.expires_at"),
        revoked_at=parse_optional_dt(item["revoked_at"], "sessions.revoked_at"),
        password_verified=parse_bool(
            item.get("password_verified", False), "sessions.password_verified"
        ),
    )


def _decode_import_preview(item: Any) -> ImportPreviewRecord:
    base = parse_base_fields(item, "import_previews")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "owner_id",
            "scope_revision",
            "file_hash",
            "normalized_rows",
            "errors",
            "expires_at",
            "state",
            "result",
        },
        "import_previews",
    )
    raw_rows = item["normalized_rows"]
    raw_errors = item["errors"]
    raw_result = item["result"]
    if (
        not isinstance(raw_rows, list)
        or not isinstance(raw_errors, list)
        or (raw_result is not None and not isinstance(raw_result, dict))
    ):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректная структура import_previews.")
    frozen_rows = []
    for row in raw_rows:
        if not isinstance(row, dict):
            raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректная строка import_previews.")
        frozen_rows.append(freeze_mapping(row))
    frozen_errors = []
    for err in raw_errors:
        if not isinstance(err, dict):
            raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректная ошибка import_previews.")
        frozen_errors.append(freeze_mapping(err))
    return ImportPreviewRecord(
        *base,
        owner_id=parse_uuid(item["owner_id"], "import_previews.owner_id"),
        scope_revision=parse_int(
            item["scope_revision"], "import_previews.scope_revision", minimum=1
        ),
        file_hash=parse_str(item["file_hash"], "import_previews.file_hash"),
        normalized_rows=tuple(frozen_rows),
        errors=tuple(frozen_errors),
        expires_at=parse_dt(item["expires_at"], "import_previews.expires_at"),
        state=parse_enum(ImportPreviewState, item["state"], "import_previews.state"),
        result=freeze_mapping(raw_result),
    )


def _decode_idempotency(item: Any) -> IdempotencyRecord:
    base = parse_base_fields(item, "idempotency_records")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "principal_id",
            "route",
            "key",
            "request_hash",
            "status_code",
            "response",
            "expires_at",
        },
        "idempotency_records",
    )
    raw_response = item["response"]
    if not isinstance(raw_response, dict):
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED", "Некорректный response в idempotency_records."
        )
    frozen_response = freeze_mapping(raw_response)
    assert frozen_response is not None
    return IdempotencyRecord(
        *base,
        principal_id=parse_uuid(item["principal_id"], "idempotency_records.principal_id"),
        route=parse_str(item["route"], "idempotency_records.route"),
        key=parse_str(item["key"], "idempotency_records.key"),
        request_hash=parse_str(item["request_hash"], "idempotency_records.request_hash"),
        status_code=parse_int(item["status_code"], "idempotency_records.status_code", minimum=100),
        response=frozen_response,
        expires_at=parse_dt(item["expires_at"], "idempotency_records.expires_at"),
    )


def _decode_media(item: Any) -> MediaRecord:
    base = parse_base_fields(item, "media")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "filename",
            "mime",
            "size",
            "sha256",
        },
        "media",
    )
    mime = parse_str(item["mime"], "media.mime")
    if mime != "image/jpeg":
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Недопустимый mime-тип медиафайла.")
    return MediaRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "media.branch_id"),
        filename=parse_str(item["filename"], "media.filename"),
        mime="image/jpeg",
        size=parse_int(item["size"], "media.size", minimum=0),
        sha256=parse_str(item["sha256"], "media.sha256"),
    )


def _decode_service_request(item: Any) -> ServiceRequestRecord:
    base = parse_base_fields(item, "service_requests")
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "author_id",
            "title",
            "equipment_id",
            "data",
        },
        "service_requests",
    )
    if not isinstance(item["data"], dict):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректные данные заявки.")
    return ServiceRequestRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], "service_requests.branch_id"),
        author_id=parse_uuid(item["author_id"], "service_requests.author_id"),
        title=parse_str(item["title"], "service_requests.title"),
        equipment_id=parse_optional_uuid(item.get("equipment_id"), "service_requests.equipment_id"),
        data=freeze_mapping(item["data"]),
    )


def _decode_engineering_record(item: Any) -> EngineeringRecord:
    key = "engineering_records"
    base = parse_base_fields(item, key)
    require_keys(
        item,
        {
            "id",
            "version",
            "created_at",
            "updated_at",
            "archived_at",
            "branch_id",
            "author_id",
            "kind",
            "data",
        },
        key,
    )
    if not isinstance(item["data"], dict):
        raise StorageCorruptedError("STORAGE_CORRUPTED", "Некорректная запись инженера.")
    return EngineeringRecord(
        *base,
        branch_id=parse_uuid(item["branch_id"], f"{key}.branch_id"),
        author_id=parse_uuid(item["author_id"], f"{key}.author_id"),
        kind=parse_str(item["kind"], f"{key}.kind"),
        data=freeze_mapping(item["data"]),
    )
