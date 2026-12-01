from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from itertools import combinations
from uuid import UUID, uuid4

from app.domain.access import PermissionAction, authorize_branch_access, authorize_role_action
from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.calculations import month_period_bounds_utc
from app.domain.clock import resolve_timezone
from app.domain.common import (
    BranchRecord,
    ConflictError,
    EngineeringRecord,
    ForbiddenError,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    StaleVersionError,
    TaskStatus,
    ValidationDomainError,
    freeze_mapping,
    thaw_value,
)
from app.domain.improvement_finance import calculate_estimate, month_at
from app.domain.repository import UnitOfWork, UnitOfWorkTransaction
from app.schemas.engineering import (
    EngineeringBranchList,
    EngineeringBranchSummary,
    EngineeringDiagnosis,
    EquipmentChoice,
    InspectionInput,
    InspectionView,
    PeerContext,
    ProfileView,
    RecommendationOption,
    RecommendationSet,
    ResourceDiagnosis,
    ResourcePoint,
    TechnicalProfile,
    TechnicalSignal,
    TechnicalWork,
)
from app.schemas.improvements import Estimate, EstimateInput, MeasureInput
from app.seed.improvement_catalog import improvement_catalog
from app.services.auth import AuthenticatedContext
from app.services.equipment_energy import active_revision
from app.services.receipt_peers import estimate_receipt_from_peers
from app.services.technical_history import (
    RESOURCES,
    UNITS,
    TechnicalHistory,
    forecast_history,
    local_month,
)
from app.storage.dataset_base import DatasetBase

D = Decimal
RULE_VERSION = "engineering-1"
PROFILE = "profile"
INSPECTION = "inspection"
PLAN = "plan"


def engineering_scope(
    auth: AuthenticatedContext,
    snapshot: ReadSnapshot,
    action: PermissionAction,
) -> AccessScope:
    user = next((u for u in snapshot.users if u.id == auth.user.id), None)
    if user is None or not user.active or user.archived_at is not None:
        raise ForbiddenError("FORBIDDEN", "Учётная запись недоступна.")
    scope = build_access_scope(user, snapshot)
    authorize_role_action(scope, action)
    return scope


def engineering_branch(snapshot: ReadSnapshot, scope: AccessScope, branch_id: UUID) -> BranchRecord:
    authorize_branch_access(scope, branch_id)
    branch = next(
        (b for b in snapshot.branches if b.id == branch_id and b.archived_at is None),
        None,
    )
    if branch is None:
        raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
    return branch


def active_records(snapshot: ReadSnapshot, branch_id: UUID, kind: str) -> list[EngineeringRecord]:
    return [
        row
        for row in snapshot.engineering_records
        if row.branch_id == branch_id and row.kind == kind and row.archived_at is None
    ]


def profile_view(snapshot: ReadSnapshot, branch_id: UUID) -> ProfileView:
    records = active_records(snapshot, branch_id, PROFILE)
    if records:
        row = records[0]
        return ProfileView(
            profile=TechnicalProfile.model_validate(thaw_value(row.data)), version=row.version
        )
    return ProfileView(profile=TechnicalProfile(), version=0)


def equipment_for(snapshot: ReadSnapshot, branch_id: UUID, equipment_id: UUID | None):
    if equipment_id is None:
        return None
    item = next(
        (
            e
            for e in snapshot.equipment
            if e.id == equipment_id and e.branch_id == branch_id and e.archived_at is None
        ),
        None,
    )
    if item is None:
        raise NotFoundError("NOT_FOUND", "Оборудование не относится к доступному ОПС.")
    return item


def write_record(
    tx: UnitOfWorkTransaction,
    scope: AccessScope,
    branch: BranchRecord,
    kind: str,
    data: dict,
    now: datetime,
    current: EngineeringRecord | None = None,
    record_id: UUID | None = None,
) -> EngineeringRecord:
    frozen = freeze_mapping(data)
    if current:
        return tx.engineering_records.update(
            replace(current, data=frozen, updated_at=now),
            scope,
            expected_version=current.version,
        )
    return tx.engineering_records.add(
        EngineeringRecord(
            record_id or uuid4(), 1, now, now, None, branch.id, scope.user_id, kind, frozen
        ),
        scope,
    )


def inspections(snapshot: ReadSnapshot, branch_id: UUID) -> list[InspectionView]:
    rows = [
        InspectionView(id=row.id, inspection=InspectionInput.model_validate(thaw_value(row.data)))
        for row in active_records(snapshot, branch_id, INSPECTION)
    ]
    return sorted(rows, key=lambda row: row.inspection.observed_at, reverse=True)


def engineering_history(
    snapshot: ReadSnapshot,
    branch: BranchRecord,
    base: DatasetBase | None,
) -> TechnicalHistory:
    return TechnicalHistory(snapshot, branch, base, profile_view(snapshot, branch.id).profile)


def signal_for_measurements(
    inspection: InspectionInput,
    equipment_type: str | None,
) -> list[TechnicalSignal]:
    readings = {reading.key: reading for reading in inspection.measurements}
    result = []
    data = {"equipment_id": inspection.equipment_id, "evidence_at": inspection.observed_at}
    pressure = readings.get("filter_pressure_pa")
    airflow = readings.get("airflow_m3h")
    if equipment_type == "ventilation" and pressure:
        if pressure.reference is None:
            result.append(
                TechnicalSignal(
                    key="filter_specification",
                    resource="electricity",
                    state="hypothesis",
                    title="Нужен паспортный предел фильтра",
                    detail=f"Замерено {pressure.value} Па.",
                    next_step="Укажите паспортный предел и подачу воздуха.",
                    **data,
                )
            )
        elif pressure.value > pressure.reference:
            equal_air = bool(
                airflow
                and airflow.reference
                and abs(airflow.value - airflow.reference) <= airflow.reference * D(".15")
            )
            result.append(
                TechnicalSignal(
                    key="filter_pressure",
                    resource="electricity",
                    state="measured" if equal_air else "hypothesis",
                    title="Повышенный перепад давления на фильтре",
                    detail=f"{pressure.value} Па при пределе {pressure.reference} Па."
                    + (" Подача воздуха сопоставима с паспортной." if equal_air else ""),
                    next_step=(
                        "Обслужите фильтр по регламенту и повторите оба замера."
                        if equal_air
                        else "Сверьте расход воздуха, состояние фильтра и режим работы."
                    ),
                    **data,
                )
            )
    for key, resource, title, action in (
        (
            "unoccupied_water_m3h",
            "water",
            "Расход воды в отсутствие людей",
            "Проверьте арматуру и локализуйте участок утечки.",
        ),
        (
            "temperature_c",
            "heat",
            "Повышенная температура в помещении",
            "Проверьте уставку и регулирование подачи тепла.",
        ),
        (
            "lighting_outside_hours",
            "electricity",
            "Освещение работает вне графика",
            "Проверьте расписание, датчики и группы освещения.",
        ),
    ):
        reading = readings.get(key)
        if reading and (reading.reference is not None or key != "temperature_c"):
            limit = reading.reference or D(0)
            if reading.value > limit:
                result.append(
                    TechnicalSignal(
                        key=key,
                        resource=resource,
                        state="measured",
                        title=title,
                        detail=f"Измерено {reading.value}, контрольное значение {limit}.",
                        next_step=action,
                        **data,
                    )
                )
    return result


def resolved_status(points, threshold: Decimal, selected: str):
    if not points or points[-1].month != selected or points[-1].actual is None:
        return "missing"
    if sum(point.actual is not None for point in points) == 1:
        return "first_receipt"
    if points[-1].expected is None or points[-1].upper is None:
        return "insufficient_history"

    def excess(point):
        return (
            point.actual is not None
            and point.expected is not None
            and point.expected > 0
            and point.upper is not None
            and point.actual > max(point.upper, point.expected * (1 + threshold / 100))
        )

    if excess(points[-1]):
        previous = points[-2] if len(points) > 1 else None
        if (
            previous
            and previous.month == month_at(selected, -1)
            and excess(previous)
            and not any(
                "Изменился график ОПС" in row.flags and row.opening_hours is None
                for row in (previous, points[-1])
            )
        ):
            return "decline"
        return "watch"
    return "normal"


class TechnicalConditionService:
    def __init__(self, uow: UnitOfWork, base: DatasetBase | None):
        self.uow = uow
        self.base = base

    def save_profile(self, auth, branch_id, payload, version, now):
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
            branch = engineering_branch(snapshot, scope, branch_id)
            records = active_records(snapshot, branch.id, PROFILE)
            current = records[0] if records else None
            if (current.version if current else 0) != version:
                raise StaleVersionError("STALE_VERSION", "Профиль изменился. Обновите страницу.")
            row = write_record(
                tx, scope, branch, PROFILE, payload.model_dump(mode="json"), now, current
            )
            tx.commit()
            return ProfileView(profile=payload, version=row.version)

    def save_inspection(self, auth, branch_id, payload, now, key):
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
            branch = engineering_branch(snapshot, scope, branch_id)
            existing = next(
                (r for r in active_records(snapshot, branch.id, INSPECTION) if r.id == key), None
            )
            if existing is not None:
                saved = InspectionInput.model_validate(thaw_value(existing.data))
                compatible = saved.model_copy(update={"photo_id": payload.photo_id}) == payload
                if compatible and existing.author_id == scope.user_id:
                    return InspectionView(id=key, inspection=saved)
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT", "Осмотр уже сохранён с другими данными."
                )
            equipment_for(snapshot, branch.id, payload.equipment_id)
            if payload.observed_at > now:
                raise ValidationDomainError("FUTURE_INSPECTION", "Дата осмотра ещё не наступила.")
            if payload.photo_id and not any(
                m.id == payload.photo_id and m.branch_id == branch.id and m.archived_at is None
                for m in snapshot.media
            ):
                raise NotFoundError("NOT_FOUND", "Фото этого отделения недоступно.")
            row = write_record(
                tx,
                scope,
                branch,
                INSPECTION,
                payload.model_dump(mode="json"),
                now,
                record_id=key,
            )
            tx.commit()
            return InspectionView(id=row.id, inspection=payload)

    def diagnose(self, auth, branch_id, month, now, *, include_peers=True):
        snapshot = auth.snapshot
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
        branch = engineering_branch(snapshot, scope, branch_id)
        profile = profile_view(snapshot, branch.id)
        history = TechnicalHistory(snapshot, branch, self.base, profile.profile)
        types = {row.id: row.code for row in snapshot.equipment_types}
        equipment = [
            EquipmentChoice(
                id=e.id,
                name=e.name,
                type_code=types.get(e.equipment_type_id, ""),
                installed_on=e.installed_on.isoformat() if e.installed_on else None,
            )
            for e in history.equipment
            if e.archived_at is None
        ]
        reasons = []
        resources = []
        markers = defaultdict(list)
        latest = None
        for resource in RESOURCES:
            observations = history.before(resource, month, now)
            points, validation = forecast_history(observations, resource, branch.timezone)
            if not points or points[-1].month != month:
                points.append(ResourcePoint(month=month, flags=["Месяц открыт"]))
            threshold = profile.profile.deviation_pct.get(resource, D(15))
            status = resolved_status(points, threshold, month)
            observed = [row.month for row in points if row.actual is not None]
            latest = (
                max([latest, *observed]) if latest and observed else max(observed, default=latest)
            )
            selected = points[-1]
            peers = None
            if status == "first_receipt" and resource in history.resources and include_peers:
                context = replace(auth, scope=scope)
                reference = estimate_receipt_from_peers(
                    self.base,
                    context,
                    branch,
                    history.resources[resource],
                    month,
                )
                peers = PeerContext(
                    count=reference.count,
                    expected=reference.quantity,
                    month=reference.month,
                    synthetic_possible=bool(self.base or snapshot.is_demo),
                )
            if len(points) > 1 and selected.unit_price is not None:
                previous = points[-2]
                if previous.unit_price is not None and previous.unit_price != selected.unit_price:
                    selected.flags.append("Изменился тариф")
            if status == "decline":
                context = {
                    "electricity": "Проверьте график, новое оборудование и работу вентиляции.",
                    "water": "Проверьте расход в закрытые часы и сантехнические узлы.",
                    "heat": "Проверьте погоду, температуру помещений и настройки подачи.",
                    "gas": "Проверьте погоду, часы горелки и фактическую нагрузку котла.",
                }[resource]
                detail = f"Два месяца выше прогнозного диапазона и порога {threshold}%."
                if resource in ("heat", "gas") and selected.hdd is None:
                    detail += " Для проверки влияния погоды внесите градусо-сутки."
                if resource == "electricity" and selected.opening_hours is None:
                    detail += " Уточните фактические часы работы."
                reasons.append(
                    TechnicalSignal(
                        key=f"excess_{resource}",
                        resource=resource,
                        state="hypothesis",
                        title="Устойчивое превышение ожидаемого расхода",
                        detail=detail,
                        next_step=context,
                    )
                )
            resources.append(
                ResourceDiagnosis(
                    resource=resource,
                    unit=UNITS[resource],
                    points=points[-24:],
                    status=status,
                    validation=validation,
                    peers=peers,
                )
            )
        branch_inspections = inspections(snapshot, branch.id)
        _, end = month_period_bounds_utc(month, branch.timezone)
        seen = set()
        equipment_types = {e.id: e.type_code for e in equipment}
        for row in branch_inspections:
            item = row.inspection
            if item.observed_at >= end or local_month(item.observed_at, branch) < month_at(
                month, -2
            ):
                continue
            if item.equipment_id is not None and item.equipment_id not in equipment_types:
                continue
            for reading in signal_for_measurements(item, equipment_types.get(item.equipment_id)):
                identifier = (item.equipment_id, reading.key)
                if identifier not in seen:
                    reasons.append(reading)
            for reading in item.measurements:
                sensor = "filter_pressure" if reading.key == "filter_pressure_pa" else reading.key
                seen.add((item.equipment_id, sensor))
                if reading.key == "filter_pressure_pa":
                    seen.add((item.equipment_id, "filter_specification"))
        works = []
        tasks = {t.id: t for t in snapshot.maintenance_tasks if t.branch_id == branch.id}
        for task in tasks.values():
            if task.archived_at or task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                continue
            overdue = task.due_at < now
            works.append(
                TechnicalWork(
                    id=task.id,
                    title=task.title,
                    due_at=task.due_at,
                    status=task.status.value,
                    overdue=overdue,
                    recurring=task.recurrence_days is not None,
                )
            )
            if overdue:
                reasons.append(
                    TechnicalSignal(
                        key=f"overdue_{task.id}",
                        resource="electricity",
                        state="scheduled",
                        title=task.title,
                        detail=f"Срок истёк {task.occurrence_date:%d.%m.%Y}.",
                        next_step="Откройте назначенную работу в календаре.",
                    )
                )
        for log in snapshot.maintenance_logs:
            if log.task_id in tasks and log.archived_at is None:
                markers[local_month(log.performed_at, branch)].append(tasks[log.task_id].title)
        for event in history.schedule_events:
            markers[local_month(event.created_at, branch)].append("Изменение графика")
        for item in equipment:
            if item.installed_on:
                markers[item.installed_on[:7]].append(f"Ввод · {item.name}")
        return EngineeringDiagnosis(
            branch_id=branch.id,
            month=month,
            latest_month=latest,
            rule_version=RULE_VERSION,
            evaluated_at=now,
            resources=resources,
            equipment=equipment,
            inspections=branch_inspections[:30],
            profile=profile,
            signals=reasons,
            works=sorted(works, key=lambda t: t.due_at)[:40],
            markers=dict(markers),
            tariffs=history.quote_tariffs(month),
            priority="urgent"
            if any(w.overdue for w in works)
            else "inspect"
            if reasons
            else "normal",
        )

    def branches(self, auth, now, query, offset, limit):
        snapshot = auth.snapshot
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
        branches = sorted(
            (
                b
                for b in snapshot.branches
                if b.archived_at is None
                and scope.allows_branch_id(b.id)
                and query.casefold() in f"{b.postal_code} {b.address}".casefold()
            ),
            key=lambda b: b.postal_code,
        )
        result = []
        for b in branches[offset : offset + limit]:
            latest = max(
                (
                    r.month
                    for r in snapshot.monthly_receipts
                    if r.branch_id == b.id
                    and r.archived_at is None
                    and r.quantity is not None
                    and r.month < local_month(now, b)
                ),
                default=None,
            )
            if self.base and b.id in self.base.branch_codes:
                latest = max(latest or "", min(month_at(local_month(now, b), -1), "2025-12"))
            tasks = [
                t
                for t in snapshot.maintenance_tasks
                if t.branch_id == b.id
                and t.archived_at is None
                and t.status in (TaskStatus.PLANNED, TaskStatus.IN_PROGRESS)
            ]
            declines = []
            if scope.role_code == RoleCode.ENGINEER:
                diagnosis = self.diagnose(
                    auth,
                    b.id,
                    latest or month_at(local_month(now, b), -1),
                    now,
                    include_peers=False,
                )
                latest = diagnosis.latest_month
                declines = [r.resource for r in diagnosis.resources if r.status == "decline"]
            result.append(
                EngineeringBranchSummary(
                    id=b.id,
                    postal_code=b.postal_code,
                    address=b.address,
                    latest_month=latest,
                    work_count=len(tasks),
                    overdue_count=sum(t.due_at < now for t in tasks),
                    declining=declines,
                )
            )
        return EngineeringBranchList(total=len(branches), items=result)

    def estimate(self, auth, branch_id, payload, tariff_month, *, snapshot=None) -> Estimate:
        snapshot = snapshot or auth.snapshot
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
        branch = engineering_branch(snapshot, scope, branch_id)
        for item in payload.measures:
            equipment = equipment_for(snapshot, branch.id, item.equipment_id)
            specification = improvement_catalog().get(item.catalog_id or "")
            if (
                equipment
                and specification
                and equipment.name == specification.title
                and item.action in ("install", "replace")
            ):
                raise ConflictError(
                    "ALREADY_INSTALLED", "Эта модернизация уже указана в паспорте узла."
                )
        history = engineering_history(snapshot, branch, self.base)
        tariffs = history.quote_tariffs(tariff_month)
        tariffs.update(payload.tariffs)
        normalized = payload.model_copy(
            update={
                "tariffs": tariffs,
                "lease_months": payload.lease_months or history.profile.lease_months,
            }
        )
        return calculate_estimate(normalized, branch.heating_kind)

    def recommend(self, auth, branch_id, month, now, budget_limit=None):
        from app.services.engineering_plans import installation_candidates

        snapshot = auth.snapshot
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
        branch = engineering_branch(snapshot, scope, branch_id)
        history = engineering_history(snapshot, branch, self.base)
        types = {row.id: row.code for row in snapshot.equipment_types}
        start = month_at(local_month(now, branch), 1)
        catalog = improvement_catalog()
        candidates = []
        tariffs = history.quote_tariffs(month)
        default_input = {
            "start_month": start,
            "tariffs": tariffs,
            "lease_months": history.profile.lease_months,
            "budget_limit_rub": budget_limit,
        }
        installed = {
            (row.catalog_id, row.equipment_id)
            for row in installation_candidates(snapshot, branch.id)
        }
        diagnosis = self.diagnose(auth, branch_id, month, now, include_peers=False)
        lighting_findings = {
            (signal.equipment_id, signal.evidence_at)
            for signal in diagnosis.signals
            if signal.key == "lighting_outside_hours" and signal.state == "measured"
        }
        outside_hours = {
            row.inspection.equipment_id: measurement.value - (measurement.reference or D(0))
            for row in diagnosis.inspections
            if (row.inspection.equipment_id, row.inspection.observed_at) in lighting_findings
            for measurement in row.inspection.measurements
            if measurement.key == "lighting_outside_hours"
        }
        _, target_end = month_period_bounds_utc(month, branch.timezone)
        day = min(now, target_end).astimezone(resolve_timezone(branch.timezone)).date()
        for item in catalog.values():
            assets = [
                e
                for e in history.equipment
                if e.archived_at is None
                and types.get(e.equipment_type_id) == item.equipment_type
                and e.name != item.title
            ]
            if item.id == "06":
                assets = [asset for asset in assets if asset.id in outside_hours] or assets[:1]
            elif item.id != "01":
                assets = assets[:1]
            for asset in assets or [None]:
                if (item.id, asset.id if asset else None) in installed:
                    continue
                if asset is None and any(
                    e.archived_at is None and e.name == item.title for e in history.equipment
                ):
                    continue
                update = {}
                if item.id in {"01", "06"} and asset:
                    revision = active_revision(asset.energy_history, day)
                    if (
                        revision and revision.is_running(day)
                        and item.id == "01" and revision.profile.power_w > 36
                    ):
                        update = {
                            "parameters": {
                                "before_w": revision.profile.power_w,
                                "after_w": D(36),
                                "hours": (
                                    sum(revision.hours_by_weekday)
                                    * 52
                                    * revision.profile.load_percent
                                    / 100
                                ),
                            },
                            "quantity": D(revision.profile.quantity),
                            "reason": "Проверьте равную освещённость для LED-панели 36 Вт.",
                        }
                    elif revision and revision.is_running(day) and item.id == "06":
                        hours = sum(revision.hours_by_weekday) * 52
                        removable = outside_hours.get(asset.id, D(0))
                        power = (
                            revision.profile.power_kw * 1000 * revision.profile.load_percent / 100
                        )
                        if 0 < power <= D("1e9") and 0 < removable <= hours:
                            update = {
                                "parameters": {
                                    "before_w": power,
                                    "after_w": power,
                                    "hours": hours,
                                    "after_hours": hours - removable,
                                },
                                "reason": (
                                    f"По осмотру можно убрать {removable:g} ч/год вне графика. "
                                    "Перед монтажом проверьте допустимость отключения линии."
                                ),
                            }
                measure = MeasureInput(
                    catalog_id=item.id,
                    action="replace"
                    if asset
                    and item.id
                    in {
                        "01",
                        "02",
                        "08",
                        "09",
                        "10",
                        "11",
                        "21",
                        "30",
                        "31",
                        "43",
                    }
                    else "install",
                    target=asset.name[:100] if asset else item.unit[:100],
                    equipment_id=asset.id if asset else None,
                    **update,
                )
                inputs = EstimateInput(
                    measures=[measure],
                    **default_input,
                )
                calculation = calculate_estimate(inputs, branch.heating_kind)
                if calculation.status != "inapplicable":
                    candidates.append(RecommendationOption(estimate=calculation, inputs=inputs))
        for signal in diagnosis.signals:
            if signal.state == "measured":
                inputs = EstimateInput(
                    measures=[
                        MeasureInput(
                            action="maintain",
                            target=signal.title[:100],
                            equipment_id=signal.equipment_id,
                            reason=f"{signal.detail} {signal.next_step}",
                        )
                    ],
                    **default_input,
                )
                candidates.append(
                    RecommendationOption(
                        estimate=calculate_estimate(inputs, branch.heating_kind),
                        inputs=inputs,
                    )
                )
        ranking = {
            "profitable": 0,
            "conditional": 1,
            "break_even": 2,
            "not_within_term": 3,
            "unprofitable": 4,
            "missing": 5,
            "inapplicable": 6,
        }

        def fitness(quote):
            npv = quote.scenarios[1].horizon_npv_rub if quote.scenarios else None
            return (
                ranking[quote.status],
                -(npv or 0),
                quote.investment_rub,
                quote.lines[0].catalog_id or "",
            )

        candidates.sort(key=lambda option: fitness(option.estimate))
        shortlist = [
            option.inputs.measures[0]
            for option in candidates
            if option.estimate.status in ("profitable", "conditional")
            and option.estimate.within_budget is not False
        ][:4]
        packages = [
            calculate_estimate(
                EstimateInput(
                    measures=list(pair),
                    **default_input,
                ),
                branch.heating_kind,
            )
            for pair in combinations(shortlist, 2)
        ]
        return RecommendationSet(
            candidates=candidates,
            compared_packages=sorted(packages, key=fitness),
            considered=len(candidates),
        )
