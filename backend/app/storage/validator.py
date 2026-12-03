import re
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from app.domain.common import (
    ConflictError,
    CustomFieldEntityType,
    CustomFieldValueType,
    DomainError,
    ReadSnapshot,
    RoleCode,
    SnapshotQuotaExceededError,
    StorageBusyError,
    ValidationDomainError,
    thaw_value,
)
from app.storage.codec import (
    COLLECTION_NAMES,
    DECIMAL_PATTERN,
    decode_snapshot_bytes,
    encode_snapshot_bytes,
    format_decimal_str,
)

POSTAL_CODE_PATTERN = re.compile(r"^[0-9]{6}$")
MONTH_PATTERN = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def require_strict_int(value: Any, code: str, message: str, *, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise ValidationDomainError(code, message)


def require_strict_bool(value: Any, code: str, message: str) -> None:
    if type(value) is not bool:
        raise ValidationDomainError(code, message)


def require_strict_str(value: Any, code: str, message: str) -> None:
    if type(value) is not str:
        raise ValidationDomainError(code, message)


def require_strict_datetime(value: Any, code: str, message: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValidationDomainError(code, message)


def require_strict_decimal(
    value: Any,
    code: str,
    message: str,
    *,
    allow_zero: bool = True,
) -> None:
    if type(value) is not Decimal or not value.is_finite():
        raise ValidationDomainError(code, message)
    if value < Decimal("0") or (not allow_zero and value == Decimal("0")):
        raise ValidationDomainError(code, message)
    try:
        format_decimal_str(value)
    except ValueError as exc:
        raise ValidationDomainError(code, message) from exc


def validate_base_record(record: Any, collection: str) -> None:
    if not isinstance(getattr(record, "id", None), UUID):
        raise ValidationDomainError("INVALID_ID", f"Некорректный UUID в коллекции {collection}.")
    require_strict_int(
        getattr(record, "version", None),
        "INVALID_VERSION",
        f"Версия записи в коллекции {collection} должна быть целым числом >= 1.",
        minimum=1,
    )
    require_strict_datetime(
        getattr(record, "created_at", None),
        "INVALID_TIMESTAMP",
        f"Некорректное поле created_at в коллекции {collection}.",
    )
    require_strict_datetime(
        getattr(record, "updated_at", None),
        "INVALID_TIMESTAMP",
        f"Некорректное поле updated_at в коллекции {collection}.",
    )
    archived_at = getattr(record, "archived_at", None)
    if archived_at is not None:
        require_strict_datetime(
            archived_at,
            "INVALID_TIMESTAMP",
            f"Некорректное поле archived_at в коллекции {collection}.",
        )


def ensure_unique_ids(items: tuple[Any, ...], collection: str) -> set[UUID]:
    seen: set[UUID] = set()
    for item in items:
        validate_base_record(item, collection)
        if item.id in seen:
            raise ConflictError("DUPLICATE_ID", f"Дублирующийся идентификатор в {collection}.")
        seen.add(item.id)
    return seen


def ensure_unique_key(keys: list[Any], error_code: str, message: str) -> None:
    if len(keys) != len(set(keys)):
        raise ConflictError(error_code, message)


def validate_custom_value_type(value: Any, value_type: CustomFieldValueType) -> None:
    if value is None:
        return
    if value_type == CustomFieldValueType.TEXT:
        if type(value) is not str:
            raise ValidationDomainError("INVALID_CUSTOM_VALUE", "Ожидалось текстовое значение.")
        return
    if value_type == CustomFieldValueType.BOOLEAN:
        if type(value) is not bool:
            raise ValidationDomainError("INVALID_CUSTOM_VALUE", "Ожидалось логическое значение.")
        return
    if value_type == CustomFieldValueType.NUMBER:
        if type(value) is not str or not DECIMAL_PATTERN.match(value):
            raise ValidationDomainError("INVALID_CUSTOM_VALUE", "Ожидалась десятичная строка.")
        try:
            Decimal(value)
        except InvalidOperation as exc:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE", "Ожидалась десятичная строка."
            ) from exc
        return
    if value_type == CustomFieldValueType.DATE:
        if type(value) is not str:
            raise ValidationDomainError("INVALID_CUSTOM_VALUE", "Ожидалась дата YYYY-MM-DD.")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValidationDomainError(
                "INVALID_CUSTOM_VALUE", "Ожидалась дата YYYY-MM-DD."
            ) from exc


def validate_snapshot(snapshot: ReadSnapshot) -> None:
    require_strict_int(
        snapshot.schema_version, "INVALID_SNAPSHOT", "Некорректная версия схемы.", minimum=1
    )
    if snapshot.schema_version != 1:
        raise ValidationDomainError("INVALID_SNAPSHOT", "Неподдерживаемая версия схемы снимка.")
    require_strict_int(
        snapshot.revision, "INVALID_SNAPSHOT", "Некорректная ревизия снимка.", minimum=0
    )
    require_strict_int(
        snapshot.seed_version, "INVALID_SNAPSHOT", "Некорректная seed_version.", minimum=1
    )
    require_strict_str(
        snapshot.methodology_version, "INVALID_SNAPSHOT", "Некорректная methodology_version."
    )
    require_strict_datetime(snapshot.generated_at, "INVALID_SNAPSHOT", "Некорректное generated_at.")
    require_strict_bool(snapshot.is_demo, "INVALID_SNAPSHOT", "Некорректный флаг is_demo.")

    for collection_name in COLLECTION_NAMES:
        items = getattr(snapshot, collection_name, None)
        if not isinstance(items, tuple):
            raise ValidationDomainError(
                "INVALID_SNAPSHOT", f"Коллекция {collection_name} должна быть неизменяемой."
            )

    ensure_unique_ids(snapshot.roles, "roles")
    user_ids = ensure_unique_ids(snapshot.users, "users")
    region_ids = ensure_unique_ids(snapshot.regions, "regions")
    settlement_ids = ensure_unique_ids(snapshot.settlements, "settlements")
    branch_type_ids = ensure_unique_ids(snapshot.branch_types, "branch_types")
    equipment_type_ids = ensure_unique_ids(snapshot.equipment_types, "equipment_types")
    resource_type_ids = ensure_unique_ids(snapshot.resource_types, "resource_types")
    maintenance_type_ids = ensure_unique_ids(snapshot.maintenance_types, "maintenance_types")
    contractor_ids = ensure_unique_ids(snapshot.contractors, "contractors")
    branch_ids = ensure_unique_ids(snapshot.branches, "branches")
    equipment_ids = ensure_unique_ids(snapshot.equipment, "equipment")
    meter_ids = ensure_unique_ids(snapshot.meters, "meters")
    ensure_unique_ids(snapshot.meter_readings, "meter_readings")
    ensure_unique_ids(snapshot.tariffs, "tariffs")
    ensure_unique_ids(snapshot.visitor_statistics, "visitor_statistics")
    task_ids = ensure_unique_ids(snapshot.maintenance_tasks, "maintenance_tasks")
    ensure_unique_ids(snapshot.maintenance_logs, "maintenance_logs")
    ensure_unique_ids(snapshot.custom_field_definitions, "custom_field_definitions")
    ensure_unique_ids(snapshot.custom_field_values, "custom_field_values")
    ensure_unique_ids(snapshot.notifications, "notifications")
    ensure_unique_ids(snapshot.audit_logs, "audit_logs")
    ensure_unique_ids(snapshot.sessions, "sessions")
    ensure_unique_ids(snapshot.import_previews, "import_previews")
    ensure_unique_ids(snapshot.idempotency_records, "idempotency_records")
    media_ids = ensure_unique_ids(snapshot.media, "media")
    ensure_unique_ids(snapshot.monthly_receipts, "monthly_receipts")
    ensure_unique_key(
        [(item.branch_id, item.resource_type_id, item.month) for item in snapshot.monthly_receipts],
        "DUPLICATE_RECEIPT",
        "За этот месяц уже есть квитанция по ресурсу.",
    )
    for receipt in snapshot.monthly_receipts:
        if (
            receipt.branch_id not in branch_ids
            or receipt.resource_type_id not in resource_type_ids
            or not MONTH_PATTERN.fullmatch(receipt.month)
            or (receipt.quantity is None and receipt.cost_rub is None)
        ):
            raise ValidationDomainError("INVALID_RECEIPT", "Некорректные сведения о квитанции.")
        for amount in (receipt.quantity, receipt.cost_rub):
            if amount is not None:
                require_strict_decimal(amount, "INVALID_RECEIPT", "Некорректная сумма или объём.")

    role_codes = {role.code for role in snapshot.roles}
    ensure_unique_key([role.code for role in snapshot.roles], "DUPLICATE_ROLE", "Дубль кода роли.")
    ensure_unique_key(
        [region.code for region in snapshot.regions], "DUPLICATE_REGION", "Дубль кода региона."
    )
    ensure_unique_key(
        [(s.region_id, s.code) for s in snapshot.settlements],
        "DUPLICATE_SETTLEMENT",
        "Дубль кода населённого пункта в регионе.",
    )
    for settlement in snapshot.settlements:
        if settlement.region_id not in region_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Населённый пункт ссылается на отсутствующий регион."
            )

    for catalog_name, items in (
        ("branch_types", snapshot.branch_types),
        ("equipment_types", snapshot.equipment_types),
        ("resource_types", snapshot.resource_types),
        ("maintenance_types", snapshot.maintenance_types),
    ):
        ensure_unique_key(
            [item.code for item in items], "DUPLICATE_CODE", f"Дубль кода в {catalog_name}."
        )
        for item in items:
            require_strict_bool(
                item.active, "INVALID_BOOL", f"Некорректный active в {catalog_name}."
            )

    for mtype in snapshot.maintenance_types:
        if mtype.default_interval_days is not None:
            require_strict_int(
                mtype.default_interval_days,
                "INVALID_INTERVAL",
                "Периодичность должна быть положительной.",
                minimum=1,
            )

    ensure_unique_key(
        [b.postal_code for b in snapshot.branches if b.archived_at is None],
        "DUPLICATE_POSTAL_CODE",
        "Почтовый индекс должен быть уникальным.",
    )
    network_ids = {item.id for item in snapshot.networks}
    if len(network_ids) != len(snapshot.networks):
        raise ValidationDomainError("DUPLICATE_ID", "Сеть указана несколько раз.")
    for item in snapshot.networks:
        if not item.name.strip():
            raise ValidationDomainError("INVALID_NETWORK", "Укажите название сети.")

    for branch in snapshot.branches:
        if branch.network_id is not None and branch.network_id not in network_ids:
            raise ValidationDomainError("FK_VIOLATION", "Сеть отделения не найдена.")
        require_strict_str(branch.postal_code, "INVALID_POSTAL_CODE", "Некорректный индекс.")
        if not POSTAL_CODE_PATTERN.match(branch.postal_code):
            raise ValidationDomainError(
                "INVALID_POSTAL_CODE", "Почтовый индекс должен содержать 6 цифр."
            )
        if branch.settlement_id not in settlement_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Отделение ссылается на отсутствующий населённый пункт."
            )
        if branch.branch_type_id not in branch_type_ids:
            raise ValidationDomainError("FK_VIOLATION", "Отделение ссылается на отсутствующий тип.")
        require_strict_decimal(
            branch.area_m2, "INVALID_DIMENSIONS", "Площадь должна быть > 0.", allow_zero=False
        )
        if branch.heated_area_m2 is not None:
            require_strict_decimal(
                branch.heated_area_m2,
                "INVALID_DIMENSIONS",
                "Отапливаемая площадь должна быть > 0.",
                allow_zero=False,
            )
            if branch.heated_area_m2 > branch.area_m2:
                raise ValidationDomainError(
                    "INVALID_HEATED_AREA", "Отапливаемая площадь не может превышать общую."
                )
        if branch.placement_type not in (None, "embedded", "detached"):
            raise ValidationDomainError(
                "INVALID_PLACEMENT_TYPE", "Неизвестное размещение отделения."
            )
        require_strict_int(
            branch.floors,
            "INVALID_DIMENSIONS",
            "Этажность должна быть целым числом >= 1.",
            minimum=1,
        )
        require_strict_decimal(
            branch.weekly_open_hours,
            "INVALID_HOURS",
            "Некорректные часы работы в неделю.",
            allow_zero=False,
        )
        if branch.weekly_open_hours > Decimal("168"):
            raise ValidationDomainError("INVALID_HOURS", "Некорректные часы работы в неделю.")
        for item in branch.schedule:
            require_strict_int(
                item.weekday, "INVALID_WEEKDAY", "День недели должен быть от 1 до 7.", minimum=1
            )
            if item.weekday > 7:
                raise ValidationDomainError("INVALID_WEEKDAY", "День недели должен быть от 1 до 7.")
        if branch.created_by_user_id is not None and branch.created_by_user_id not in user_ids:
            raise ValidationDomainError("FK_VIOLATION", "Автор создания отделения не найден.")
        for uid in branch.responsible_user_ids:
            if uid not in user_ids:
                raise ValidationDomainError("FK_VIOLATION", "Ответственный пользователь не найден.")
        for pid in branch.photo_ids:
            if pid not in media_ids:
                raise ValidationDomainError("FK_VIOLATION", "Фотография отделения не найдена.")

    branches_by_id = {branch.id: branch for branch in snapshot.branches}
    for user in snapshot.users:
        require_strict_bool(user.active, "INVALID_BOOL", "Некорректный active пользователя.")
        if user.role_code not in role_codes:
            raise ValidationDomainError("FK_VIOLATION", "Неизвестная роль пользователя.")
        for bid in user.branch_ids:
            if bid not in branch_ids:
                raise ValidationDomainError(
                    "FK_VIOLATION", "Область пользователя содержит неизвестное отделение."
                )
        for rid in user.region_ids:
            if rid not in region_ids:
                raise ValidationDomainError(
                    "FK_VIOLATION", "Область пользователя содержит неизвестный регион."
                )
        if user.role_code == RoleCode.EMPLOYEE and not user.branch_ids:
            raise ValidationDomainError(
                "INVALID_SCOPE", "Для сотрудника должна быть задана область отделений."
            )
        if user.role_code == RoleCode.NETWORK_OWNER:
            if user.network_id not in network_ids or user.branch_ids or user.region_ids:
                raise ValidationDomainError(
                    "INVALID_SCOPE", "Владельцу требуется назначенная сеть."
                )
        elif user.role_code == RoleCode.ENGINEER:
            if (
                user.network_id not in network_ids
                or not user.branch_ids
                or user.region_ids
                or any(branches_by_id[bid].network_id != user.network_id for bid in user.branch_ids)
            ):
                raise ValidationDomainError(
                    "INVALID_SCOPE", "Инженеру требуются отделения своей сети."
                )
        elif user.network_id is not None:
            raise ValidationDomainError("INVALID_SCOPE", "Назначение сети доступно владельцу.")

    equip_by_id = {eq.id: eq for eq in snapshot.equipment}
    for eq in snapshot.equipment:
        if eq.branch_id not in branch_ids or eq.equipment_type_id not in equipment_type_ids:
            raise ValidationDomainError("FK_VIOLATION", "Некорректная ссылка оборудования.")
        if eq.installed_on is not None and not isinstance(eq.installed_on, date):
            raise ValidationDomainError("INVALID_DATE", "Некорректная дата установки оборудования.")

    meters_by_id = {m.id: m for m in snapshot.meters}
    for meter in snapshot.meters:
        if meter.branch_id not in branch_ids or meter.resource_type_id not in resource_type_ids:
            raise ValidationDomainError("FK_VIOLATION", "Некорректная ссылка прибора учёта.")
        require_strict_decimal(
            meter.multiplier,
            "INVALID_METER",
            "Множитель прибора должен быть > 0.",
            allow_zero=False,
        )
        require_strict_decimal(
            meter.initial_value, "INVALID_METER", "Начальное показание должно быть >= 0."
        )
        require_strict_datetime(
            meter.installed_at, "INVALID_TIMESTAMP", "Некорректное installed_at."
        )
        if meter.retired_at is not None:
            require_strict_datetime(
                meter.retired_at, "INVALID_TIMESTAMP", "Некорректное retired_at."
            )
            if meter.retired_at < meter.installed_at:
                raise ValidationDomainError(
                    "INVALID_METER_DATES", "Дата вывода прибора раньше установки."
                )
        if meter.replacement_of_id is not None:
            prev = meters_by_id.get(meter.replacement_of_id)
            if (
                prev is None
                or prev.branch_id != meter.branch_id
                or prev.resource_type_id != meter.resource_type_id
            ):
                raise ValidationDomainError(
                    "FK_VIOLATION", "Заменяемый прибор несовместим или не найден."
                )
        if meter.equipment_id is not None:
            linked_eq = equip_by_id.get(meter.equipment_id)
            if linked_eq is None or linked_eq.branch_id != meter.branch_id:
                raise ValidationDomainError(
                    "FK_VIOLATION", "Связанное оборудование не принадлежит отделению."
                )

    ensure_unique_key(
        [(r.meter_id, r.measured_at) for r in snapshot.meter_readings if r.archived_at is None],
        "DUPLICATE_READING",
        "Повторное показание прибора на ту же дату.",
    )
    for reading in snapshot.meter_readings:
        if reading.meter_id not in meter_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Показание ссылается на отсутствующий прибор."
            )
        require_strict_datetime(
            reading.measured_at, "INVALID_TIMESTAMP", "Некорректная дата показания."
        )
        require_strict_decimal(
            reading.value, "INVALID_READING", "Показание не может быть отрицательным."
        )

    tariffs_by_pair: dict[tuple[UUID, UUID], list[tuple[Any, Any]]] = {}
    for tariff in snapshot.tariffs:
        require_strict_decimal(
            tariff.fixed_monthly_rub, "INVALID_TARIFF", "Некорректная фиксированная часть."
        )
        if tariff.branch_id not in branch_ids or tariff.resource_type_id not in resource_type_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Тариф ссылается на неизвестное отделение или ресурс."
            )
        require_strict_decimal(
            tariff.price_per_unit, "INVALID_TARIFF", "Цена тарифа не может быть отрицательной."
        )
        require_strict_datetime(tariff.valid_from, "INVALID_TIMESTAMP", "Некорректное valid_from.")
        if tariff.valid_to is not None:
            require_strict_datetime(tariff.valid_to, "INVALID_TIMESTAMP", "Некорректное valid_to.")
            if tariff.valid_to <= tariff.valid_from:
                raise ValidationDomainError(
                    "INVALID_TARIFF_RANGE", "Окончание тарифа должно быть позже начала."
                )
        if tariff.currency != "RUB":
            raise ValidationDomainError("INVALID_TARIFF", "Допустима только валюта RUB.")
        if tariff.archived_at is None:
            pair = (tariff.branch_id, tariff.resource_type_id)
            tariffs_by_pair.setdefault(pair, []).append((tariff.valid_from, tariff.valid_to))

    for intervals in tariffs_by_pair.values():
        ordered = sorted(intervals, key=lambda pair: pair[0])
        for index in range(len(ordered) - 1):
            _, current_to = ordered[index]
            next_from, _ = ordered[index + 1]
            if current_to is None or current_to > next_from:
                raise ValidationDomainError(
                    "TARIFF_OVERLAP", "Интервалы тарифов не должны пересекаться."
                )

    ensure_unique_key(
        [(v.branch_id, v.month) for v in snapshot.visitor_statistics if v.archived_at is None],
        "DUPLICATE_VISITOR_MONTH",
        "Дублирующая запись посещаемости за месяц.",
    )
    for visitor in snapshot.visitor_statistics:
        if visitor.branch_id not in branch_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Посещаемость ссылается на неизвестное отделение."
            )
        require_strict_str(visitor.month, "INVALID_VISITOR", "Месяц должен быть строкой YYYY-MM.")
        if not MONTH_PATTERN.match(visitor.month):
            raise ValidationDomainError("INVALID_VISITOR", "Некорректный формат месяца.")
        require_strict_int(
            visitor.visitors,
            "INVALID_VISITOR",
            "Количество посетителей должно быть целым числом >= 0.",
            minimum=0,
        )

    ensure_unique_key(
        [
            (t.series_id, t.occurrence_date)
            for t in snapshot.maintenance_tasks
            if t.series_id is not None and t.archived_at is None
        ],
        "DUPLICATE_TASK_OCCURRENCE",
        "Дубль повторяющегося вхождения работы.",
    )
    for task in snapshot.maintenance_tasks:
        if (
            task.branch_id not in branch_ids
            or task.maintenance_type_id not in maintenance_type_ids
            or task.assigned_user_id not in user_ids
        ):
            raise ValidationDomainError(
                "FK_VIOLATION", "Некорректные ссылки эксплуатационной работы."
            )
        if task.contractor_id is not None and task.contractor_id not in contractor_ids:
            raise ValidationDomainError("FK_VIOLATION", "Подрядчик работы не найден.")
        require_strict_datetime(task.due_at, "INVALID_TIMESTAMP", "Некорректный срок работы.")
        if not isinstance(task.occurrence_date, date):
            raise ValidationDomainError("INVALID_DATE", "Некорректная дата вхождения работы.")
        if task.recurrence_days is not None:
            require_strict_int(
                task.recurrence_days,
                "INVALID_RECURRENCE",
                "Некорректная периодичность работы.",
                minimum=1,
            )
            if task.series_id is None:
                raise ValidationDomainError(
                    "INVALID_RECURRENCE", "Для периодической работы требуется series_id."
                )

    from pydantic import ValidationError

    from app.schemas.service_requests import RequestData

    ensure_unique_ids(snapshot.service_requests, "service_requests")
    linked_tasks = []
    tasks_by_id = {task.id: task for task in snapshot.maintenance_tasks}
    for item in snapshot.service_requests:
        try:
            data = RequestData.model_validate(thaw_value(item.data))
        except ValidationError as exc:
            raise ValidationDomainError("INVALID_REQUEST", "Некорректные данные заявки.") from exc
        if item.branch_id not in branch_ids or item.author_id not in user_ids:
            raise ValidationDomainError("FK_VIOLATION", "Некорректная ссылка заявки.")
        if item.equipment_id is not None and not any(
            e.id == item.equipment_id and e.branch_id == item.branch_id for e in snapshot.equipment
        ):
            raise ValidationDomainError("FK_VIOLATION", "Оборудование заявки из другого отделения.")
        if data.expense is not None:
            if (
                data.quote_status != "approved"
                or data.work_status != "completed"
                or data.expense.amount_rub != data.quote_amount_rub
            ):
                raise ValidationDomainError(
                    "INVALID_SERVICE_EXPENSE",
                    "Расход должен соответствовать согласованной стоимости и принятой работе.",
                )
            if (
                data.expense.confirmed_by not in user_ids
                or data.expense.issuer_id != data.assigned_user_id
            ):
                raise ValidationDomainError("FK_VIOLATION", "Некорректный участник квитанции.")
        if data.task_id:
            task = tasks_by_id.get(data.task_id)
            if (
                task is None
                or task.branch_id != item.branch_id
                or task.assigned_user_id != data.assigned_user_id
            ):
                raise ValidationDomainError("FK_VIOLATION", "Некорректная связанная работа.")
            linked_tasks.append(data.task_id)
        if (data.status == "accepted") != (data.task_id is not None):
            raise ValidationDomainError("INVALID_REQUEST_STATE", "Неверный статус заявки.")
    ensure_unique_key(
        linked_tasks, "DUPLICATE_REQUEST_TASK", "Работа уже связана с другой заявкой."
    )

    from app.schemas.engineering import InspectionInput, PlanState, TechnicalProfile

    models = {"inspection": InspectionInput, "plan": PlanState, "profile": TechnicalProfile}
    request_by_id = {row.id: row for row in snapshot.service_requests}
    equipment_by_id = {row.id: row for row in snapshot.equipment}
    ensure_unique_key(
        [
            e.branch_id
            for e in snapshot.engineering_records
            if e.kind == "profile" and not e.archived_at
        ],
        "DUPLICATE_TECHNICAL_PROFILE",
        "У ОПС уже есть технический профиль.",
    )
    for entry in snapshot.engineering_records:
        if entry.branch_id not in branch_ids or entry.author_id not in user_ids:
            raise ValidationDomainError("FK_VIOLATION", "Некорректная ссылка в записи инженера.")
        if entry.kind not in models:
            raise ValidationDomainError("INVALID_ENGINEERING_RECORD", "Неизвестный вид записи.")
        try:
            parsed = models[entry.kind].model_validate(thaw_value(entry.data))
        except ValidationError as exc:
            raise ValidationDomainError(
                "INVALID_ENGINEERING_RECORD",
                "Некорректные данные записи инженера.",
            ) from exc
        if isinstance(parsed, InspectionInput) and parsed.equipment_id is not None:
            equipment = equipment_by_id.get(parsed.equipment_id)
            if equipment is None or equipment.branch_id != entry.branch_id:
                raise ValidationDomainError("FK_VIOLATION", "Некорректный узел осмотра.")
        if isinstance(parsed, PlanState):
            ensure_unique_key(
                [link.index for link in parsed.links],
                "DUPLICATE_PLAN_ITEM",
                "К позиции плана уже привязана заявка.",
            )
            for link in parsed.links:
                request = request_by_id.get(link.request_id)
                if (
                    request is None
                    or request.branch_id != entry.branch_id
                    or request.data.get("engineering_plan_id") != str(entry.id)
                    or request.data.get("engineering_plan_index") != link.index
                    or not 0 <= link.index < len(parsed.plan.estimate.measures)
                ):
                    raise ValidationDomainError("FK_VIOLATION", "Заявка относится к другому плану.")

    for log in snapshot.maintenance_logs:
        if log.task_id not in task_ids or log.author_user_id not in user_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Журнал работы ссылается на неизвестную запись."
            )
        require_strict_datetime(log.performed_at, "INVALID_TIMESTAMP", "Некорректное performed_at.")

    defs_by_id = {d.id: d for d in snapshot.custom_field_definitions}
    for definition in snapshot.custom_field_definitions:
        require_strict_bool(definition.required, "INVALID_BOOL", "Некорректный флаг required.")
        require_strict_bool(definition.active, "INVALID_BOOL", "Некорректный флаг active.")

    ensure_unique_key(
        [
            (d.entity_type, d.key)
            for d in snapshot.custom_field_definitions
            if d.archived_at is None
        ],
        "DUPLICATE_FIELD_KEY",
        "Ключ пользовательского поля должен быть уникальным в рамках типа объекта.",
    )
    ensure_unique_key(
        [
            (v.definition_id, v.entity_id)
            for v in snapshot.custom_field_values
            if v.archived_at is None
        ],
        "DUPLICATE_FIELD_VALUE",
        "Повторное значение пользовательского поля для сущности.",
    )
    for cf_val in snapshot.custom_field_values:
        definition = defs_by_id.get(cf_val.definition_id)
        if definition is None:
            raise ValidationDomainError(
                "FK_VIOLATION", "Определение пользовательского поля не найдено."
            )
        if (
            definition.entity_type == CustomFieldEntityType.BRANCH
            and cf_val.entity_id not in branch_ids
        ):
            raise ValidationDomainError(
                "FK_VIOLATION", "Значение поля ссылается на отсутствующее отделение."
            )
        if (
            definition.entity_type == CustomFieldEntityType.EQUIPMENT
            and cf_val.entity_id not in equipment_ids
        ):
            raise ValidationDomainError(
                "FK_VIOLATION", "Значение поля ссылается на отсутствующее оборудование."
            )
        if (
            definition.entity_type == CustomFieldEntityType.TASK
            and cf_val.entity_id not in task_ids
        ):
            raise ValidationDomainError(
                "FK_VIOLATION", "Значение поля ссылается на отсутствующую работу."
            )
        validate_custom_value_type(cf_val.value, definition.value_type)

    ensure_unique_key(
        [(n.task_id, n.occurrence_date, n.kind, n.recipient_id) for n in snapshot.notifications],
        "DUPLICATE_NOTIFICATION",
        "Дубль уведомления.",
    )
    for notification in snapshot.notifications:
        if notification.recipient_id not in user_ids or notification.task_id not in task_ids:
            raise ValidationDomainError("FK_VIOLATION", "Некорректная ссылка уведомления.")
        if notification.read_at is not None:
            require_strict_datetime(
                notification.read_at, "INVALID_TIMESTAMP", "Некорректное read_at уведомления."
            )

    for audit in snapshot.audit_logs:
        if audit.actor_id not in user_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Запись аудита ссылается на неизвестного пользователя."
            )
        require_strict_datetime(
            audit.timestamp, "INVALID_TIMESTAMP", "Некорректный timestamp аудита."
        )

    ensure_unique_key(
        [s.token_hash for s in snapshot.sessions],
        "DUPLICATE_SESSION_HASH",
        "Дубль хэша сессии.",
    )
    for session in snapshot.sessions:
        if session.user_id not in user_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Сессия ссылается на неизвестного пользователя."
            )
        require_strict_datetime(session.expires_at, "INVALID_TIMESTAMP", "Некорректный expires_at.")
        if session.revoked_at is not None:
            require_strict_datetime(
                session.revoked_at, "INVALID_TIMESTAMP", "Некорректный revoked_at."
            )

    for preview in snapshot.import_previews:
        if preview.owner_id not in user_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Предпросмотр импорта ссылается на неизвестного пользователя."
            )
        require_strict_int(
            preview.scope_revision,
            "INVALID_VERSION",
            "scope_revision должен быть целым числом >= 1.",
            minimum=1,
        )
        require_strict_datetime(preview.expires_at, "INVALID_TIMESTAMP", "Некорректный expires_at.")

    ensure_unique_key(
        [(r.principal_id, r.route, r.key) for r in snapshot.idempotency_records],
        "DUPLICATE_IDEMPOTENCY",
        "Дубль ключа идемпотентности.",
    )
    for idemp in snapshot.idempotency_records:
        require_strict_int(
            idemp.status_code,
            "INVALID_STATUS_CODE",
            "status_code должен быть целым числом >= 100.",
            minimum=100,
        )
        require_strict_datetime(idemp.expires_at, "INVALID_TIMESTAMP", "Некорректный expires_at.")

    for item_media in snapshot.media:
        if item_media.branch_id not in branch_ids:
            raise ValidationDomainError(
                "FK_VIOLATION", "Медиафайл ссылается на неизвестное отделение."
            )
        if item_media.mime != "image/jpeg":
            raise ValidationDomainError("INVALID_MEDIA", "Допустим только mime-тип image/jpeg.")
        require_strict_int(item_media.size, "INVALID_MEDIA", "Размер файла >= 0.", minimum=0)


def validate_snapshot_changes(snapshot: ReadSnapshot, previous: ReadSnapshot) -> None:
    # The loaded snapshot has already validated this history and its foreign keys.
    if (
        snapshot.meter_readings == previous.meter_readings
        and snapshot.tariffs == previous.tariffs
        and snapshot.visitor_statistics == previous.visitor_statistics
        and snapshot.meters == previous.meters
        and snapshot.branches == previous.branches
        and snapshot.resource_types == previous.resource_types
    ):
        snapshot = replace(snapshot, meter_readings=(), tariffs=(), visitor_statistics=())
    validate_snapshot(snapshot)


def validate_snapshot_for_write(snapshot: ReadSnapshot) -> bytes:
    validate_snapshot(snapshot)
    try:
        payload = encode_snapshot_bytes(snapshot)
        decoded = decode_snapshot_bytes(payload)
        validate_snapshot(decoded)
    except DomainError as exc:
        if isinstance(exc, (StorageBusyError, SnapshotQuotaExceededError)):
            raise
        raise ValidationDomainError("INVALID_SNAPSHOT", exc.message) from exc
    except (TypeError, ValueError, InvalidOperation) as exc:
        raise ValidationDomainError(
            "INVALID_SNAPSHOT",
            f"Снимок содержит некорректные или несериализуемые значения: {exc}",
        ) from exc
    return payload
