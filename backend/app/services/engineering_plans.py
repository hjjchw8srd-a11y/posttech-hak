from dataclasses import replace
from decimal import Decimal
from uuid import UUID, uuid5

from app.domain.access import PermissionAction
from app.domain.common import (
    ConflictError,
    EquipmentRecord,
    ForbiddenError,
    NotFoundError,
    RoleCode,
    StaleVersionError,
    ValidationDomainError,
    thaw_value,
)
from app.domain.equipment_energy import ELECTRIC_TYPES, EnergyProfile
from app.domain.improvement_finance import bill, month_at
from app.schemas.engineering import (
    EffectSummary,
    PlanInput,
    PlanLink,
    PlanState,
    PlanView,
    VerifiedPlanEffect,
)
from app.schemas.service_requests import RequestCreateDTO
from app.seed.improvement_catalog import improvement_catalog
from app.services.catalogs import hash_request_payload, make_audit_record, make_idempotency_record
from app.services.equipment_energy import (
    active_revision,
    calculate_month,
    make_revision,
    retire_for_replacement,
)
from app.services.service_requests import ServiceRequestsService, request_dto
from app.services.technical_condition import (
    PLAN,
    TechnicalConditionService,
    active_records,
    engineering_branch,
    engineering_history,
    engineering_scope,
    equipment_for,
    write_record,
)
from app.services.technical_history import forecast_history, local_month


def stored_plan(record) -> PlanState:
    return PlanState.model_validate(thaw_value(record.data))


def plan_record(snapshot, scope, branch_id, plan_id):
    branch = engineering_branch(snapshot, scope, branch_id)
    row = next((r for r in active_records(snapshot, branch.id, PLAN) if r.id == plan_id), None)
    if row is None:
        raise NotFoundError("NOT_FOUND", "План этого отделения недоступен.")
    return row


def plan_view(snapshot, row, *, requests=True) -> PlanView:
    state = stored_plan(row)
    if requests and state.links:
        records = {r.id: r for r in snapshot.service_requests if r.branch_id == row.branch_id}
        state.links = [
            link.model_copy(update={"request": request_dto(records[link.request_id])})
            if link.request_id in records
            else link
            for link in state.links
        ]
    return PlanView(
        id=row.id,
        version=row.version,
        branch_id=row.branch_id,
        created_at=row.created_at,
        **state.model_dump(),
    )


def plan_author(row, scope):
    if row and row.author_id != scope.user_id and scope.role_code != RoleCode.NETWORK_OWNER:
        raise ForbiddenError("FORBIDDEN", "Изменять черновик может его автор или владелец сети.")


def installation_candidates(snapshot, branch_id):
    finished = {
        row.id
        for row in snapshot.service_requests
        if row.branch_id == branch_id
        and row.data.get("work_status") == "completed"
        and row.data.get("installed_equipment_id")
    }
    for row in active_records(snapshot, branch_id, PLAN):
        state = stored_plan(row)
        for link in state.links:
            if link.request_id in finished:
                yield state.plan.estimate.measures[link.index]


def verify_unique_installations(snapshot, branch_id, measures):
    completed = {
        (item.catalog_id, item.target.casefold(), item.equipment_id)
        for item in installation_candidates(snapshot, branch_id)
    }
    if any(
        item.action in ("install", "replace")
        and (item.catalog_id, item.target.casefold(), item.equipment_id) in completed
        for item in measures
    ):
        raise ConflictError("ALREADY_INSTALLED", "Эта мера для выбранного узла уже выполнена.")


class EngineeringPlansService:
    def __init__(self, uow, base):
        self.uow = uow
        self.base = base

    def list(self, auth, branch_id):
        scope = engineering_scope(auth, auth.snapshot, PermissionAction.ENGINEERING_READ)
        engineering_branch(auth.snapshot, scope, branch_id)
        rows = sorted(
            active_records(auth.snapshot, branch_id, PLAN),
            key=lambda row: row.updated_at,
            reverse=True,
        )
        return [plan_view(auth.snapshot, row) for row in rows[:50]]

    def save(
        self, auth, branch_id, payload: PlanInput, now, key, request_id, plan_id=None, version=None
    ):
        route = f"engineering.plan.save/{branch_id}/{plan_id or 'new'}"
        digest = hash_request_payload(payload.model_dump(mode="json"))
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
            branch = engineering_branch(snapshot, scope, branch_id)
            current = plan_record(snapshot, scope, branch_id, plan_id) if plan_id else None
            plan_author(current, scope)
            replay = tx.find_or_check_idempotency(scope.user_id, route, str(key), digest)
            if replay:
                return PlanView.model_validate(thaw_value(replay.response))
            if current:
                if current.version != version:
                    raise StaleVersionError("STALE_VERSION", "План изменился. Обновите страницу.")
                if stored_plan(current).links:
                    raise ConflictError("PLAN_SUBMITTED", "У отправленного плана уже есть заявки.")
            calculation = TechnicalConditionService(self.uow, self.base).estimate(
                auth,
                branch.id,
                payload.estimate,
                payload.assessment_month,
                snapshot=snapshot,
            )
            state = PlanState(plan=payload, calculation=calculation)
            row = write_record(tx, scope, branch, PLAN, state.model_dump(mode="json"), now, current)
            view = plan_view(snapshot, row)
            return self.remember(
                tx, view, route, digest, scope.user_id, key, request_id, now, current
            )

    def submit(self, auth, branch_id, plan_id, now, key, request_id, version):
        route = f"engineering.plan.submit/{branch_id}/{plan_id}"
        digest = hash_request_payload({"version": version})
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
            branch = engineering_branch(snapshot, scope, branch_id)
            current = plan_record(snapshot, scope, branch_id, plan_id)
            plan_author(current, scope)
            replay = tx.find_or_check_idempotency(scope.user_id, route, str(key), digest)
            if replay:
                return PlanView.model_validate(thaw_value(replay.response))
            state = stored_plan(current)
            if state.links:
                return plan_view(snapshot, current)
            if current.version != version:
                raise StaleVersionError("STALE_VERSION", "План изменился. Обновите страницу.")
            if state.calculation.status == "inapplicable":
                raise ValidationDomainError("PLAN_INAPPLICABLE", "Устраните несовместимые меры.")
            if state.calculation.within_budget is False:
                raise ValidationDomainError("PLAN_BUDGET", "Смета превышает лимит бюджета.")
            verify_unique_installations(snapshot, branch.id, state.plan.estimate.measures)
            links = []
            created = []
            for index, measure in enumerate(state.plan.estimate.measures):
                if measure.catalog_id is None and (
                    measure.action == "install"
                    or (measure.action == "replace" and not measure.equipment_id)
                ):
                    raise ValidationDomainError(
                        "EQUIPMENT_TYPE_REQUIRED",
                        "Выберите меру из каталога или узел для замены.",
                    )
                if not measure.reason.strip():
                    raise ValidationDomainError("PLAN_REASON", "Обоснуйте каждую работу.")
                quote = state.calculation.lines[index]
                summary = quote.scenarios[1]
                estimate_text = (
                    f"Смета {quote.cost.total:,.0f} ₽."
                    + (
                        f" Чистая оценка {summary.annual_net_rub:,.0f} ₽/год."
                        if summary.annual_net_rub is not None and not quote.reasons
                        else ""
                    )
                    + (
                        f" Плановая дата {measure.planned_on:%d.%m.%Y}."
                        if measure.planned_on
                        else ""
                    )
                )
                description = f"{measure.reason}\n{estimate_text}\nУзел · {measure.target}"
                payload = RequestCreateDTO(
                    branch_id=branch.id,
                    equipment_id=measure.equipment_id,
                    title=quote.title[:180],
                    description=description,
                )
                record = ServiceRequestsService.create_in_tx(
                    tx,
                    snapshot,
                    scope,
                    payload,
                    now,
                    record_id=uuid5(current.id, f"measure-{index}"),
                    plan_id=current.id,
                    plan_index=index,
                )
                links.append(PlanLink(index=index, request_id=record.id))
                created.append(record)
            state.links = links
            row = write_record(tx, scope, branch, PLAN, state.model_dump(mode="json"), now, current)
            view = plan_view(
                replace(
                    snapshot,
                    service_requests=(*snapshot.service_requests, *created),
                ),
                row,
            )
            return self.remember(
                tx, view, route, digest, scope.user_id, key, request_id, now, current
            )

    @staticmethod
    def remember(tx, view, route, digest, user_id, key, request_id, now, before):
        serialized = view.model_dump(mode="json")
        tx.append_audit(
            make_audit_record(
                actor_id=user_id,
                action=route,
                entity_type="engineering_plan",
                entity_id=view.id,
                before={"version": before.version} if before else None,
                after={"version": view.version, "items": len(view.plan.estimate.measures)},
                request_id=request_id,
                now=now,
            )
        )
        tx.save_idempotency_record(
            make_idempotency_record(
                principal_id=user_id,
                route=route,
                key=key,
                request_hash=digest,
                status_code=201 if before is None else 200,
                response=serialized,
                now=now,
            )
        )
        return view

    def effect(self, auth, branch_id, plan_id, now) -> VerifiedPlanEffect:
        snapshot = auth.snapshot
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_READ)
        branch = engineering_branch(snapshot, scope, branch_id)
        record = plan_record(snapshot, scope, branch_id, plan_id)
        plan = plan_view(snapshot, record)
        base = next((s for s in plan.calculation.scenarios if s.name == "base"), None)
        complete = {
            link.index: link.request.data
            for link in plan.links
            if link.request
            and link.request.data.work_status == "completed"
            and link.request.data.commissioned_on
        }
        predicted = base.annual_net_rub if base and not plan.calculation.reasons else None
        result = VerifiedPlanEffect(
            completed=len(complete),
            predicted_annual_rub=predicted,
            actual_cost_rub=sum((d.actual_cost_rub or 0 for d in complete.values()), Decimal(0))
            if complete
            else None,
            comparable_months=0,
            effects=[],
            warnings=[],
        )
        if not complete:
            result.warnings.append("Дождитесь принятия работы владельцем.")
            return result
        intervention = min(data.commissioned_on.isoformat()[:7] for data in complete.values())
        start = month_at(max(data.commissioned_on.isoformat()[:7] for data in complete.values()), 1)
        end = month_at(local_month(now, branch), -1)
        if end < start:
            result.warnings.append("Понадобится первый полный месяц после ввода.")
            return result
        if len(complete) > 1:
            result.warnings.append("Показан суммарный эффект работ на общей границе учёта.")
        if len(complete) < len(plan.links):
            result.warnings.append(
                "Часть запланированных работ ещё проходит согласование или выполнение."
            )
        concurrent = [
            other.title
            for other in snapshot.service_requests
            if other.branch_id == branch.id
            and other.data.get("work_status") == "completed"
            and other.data.get("engineering_plan_id") != str(plan.id)
            and str(other.data.get("commissioned_on") or "")[:7] >= intervention
        ]
        if concurrent:
            result.warnings.append("Совпавшие по времени работы · " + ", ".join(concurrent[:8]))
        result.warnings.append("Оценка по сравнению с прогнозом для всего ОПС.")
        history = engineering_history(snapshot, branch, self.base)
        installed = {
            d.installed_equipment_id for d in complete.values() if d.installed_equipment_id
        }
        replaced = {e.replaces_equipment_id for e in history.equipment if e.id in installed}
        baseline_assets = tuple(
            replace(
                e,
                energy_history=tuple(
                    rev
                    for rev in e.energy_history
                    if rev.profile.effective_on.isoformat()[:7] < intervention
                ),
            )
            if e.id in replaced
            else e
            for e in history.equipment
            if e.id not in installed
        )
        resources = {
            effect.resource
            for index in complete
            for effect in plan.calculation.lines[index].effects
        }
        months = set()
        for resource in sorted(resources):
            observations = history.before(resource, end, now)
            if installed and resource == "electricity":
                for observed in observations:
                    if observed.point.month >= intervention:
                        changes, _ = calculate_month(baseline_assets, observed.point.month)
                        observed.point = observed.point.model_copy(
                            update={
                                "equipment_adjustment": sum(changes.values(), Decimal(0)),
                            }
                        )
            points, _ = forecast_history(observations, resource, branch.timezone, intervention)
            for point in points[-12:]:
                if point.month < start or point.actual is None or point.expected is None:
                    continue
                tariff = history.tariff(resource, point.month)
                months.add(point.month)
                result.effects.append(
                    EffectSummary(
                        resource=resource,
                        month=point.month,
                        actual=point.actual,
                        expected_without=point.expected,
                        saved_quantity=point.expected - point.actual,
                        estimated_rub=bill(point.expected, tariff) - bill(point.actual, tariff)
                        if tariff
                        else None,
                        interval_low=point.lower - point.actual
                        if point.lower is not None
                        else None,
                        interval_high=point.upper - point.actual
                        if point.upper is not None
                        else None,
                    )
                )
        result.comparable_months = len(months)
        if not months:
            result.warnings.append("Пока нет сопоставимых полных квитанций и базового прогноза.")
        return result


def confirm_installation(tx, snapshot, scope, record, data, now) -> UUID | None:
    plan = plan_record(snapshot, scope, record.branch_id, data.engineering_plan_id)
    state = stored_plan(plan)
    index = data.engineering_plan_index
    if index is None or not any(
        link.index == index and link.request_id == record.id for link in state.links
    ):
        raise ConflictError("PLAN_LINK_INVALID", "Проверьте связь работы с планом.")
    measure = state.plan.estimate.measures[index]
    if measure.action not in ("replace", "install"):
        return None
    if data.commissioned_on is None:
        raise ValidationDomainError("WORK_FACT_REQUIRED", "Укажите дату ввода оборудования.")
    verify_unique_installations(snapshot, record.branch_id, [measure])
    item = improvement_catalog().get(measure.catalog_id or "")
    old = (
        equipment_for(snapshot, record.branch_id, measure.equipment_id)
        if measure.action == "replace"
        else None
    )
    type_record = next(
        (
            e
            for e in snapshot.equipment_types
            if e.active
            and e.archived_at is None
            and (
                e.code == item.equipment_type
                if item
                else old is not None and e.id == old.equipment_type_id
            )
        ),
        None,
    )
    if type_record is None:
        raise ValidationDomainError(
            "EQUIPMENT_TYPE_REQUIRED", "Для ввода нужен действующий тип оборудования."
        )
    if old and old.equipment_type_id != type_record.id:
        raise ValidationDomainError("REPLACEMENT_TYPE", "У заменяемого оборудования другой тип.")
    new_id = uuid5(record.id, "commissioned-unit")
    branch = engineering_branch(snapshot, scope, record.branch_id)
    energy = ()
    installed = data.commissioned_on
    if (
        type_record.code in ELECTRIC_TYPES
        and item
        and item.id in ("01", "02", "08", "09", "10", "11")
    ):
        power = measure.parameters.get("after_w")
        quantity = int(measure.quantity)
        previous = active_revision(old.energy_history, installed) if old else None
        if power and power <= 1_000_000 and quantity == measure.quantity and quantity <= 10000:
            profile = EnergyProfile(
                effective_on=installed,
                power_w=power,
                quantity=quantity,
                load_percent=previous.profile.load_percent if previous else Decimal(100),
                schedule_mode=previous.profile.schedule_mode if previous else "branch",
                weekdays=previous.profile.weekdays if previous else (),
                hours_per_day=previous.profile.hours_per_day if previous else None,
                included_in_baseline=False,
            )
            if previous or branch.schedule:
                energy = (
                    make_revision(profile, type_record.code, branch, None, scope.user_id, now),
                )
    if old:
        retired = (
            retire_for_replacement(old, installed, scope.user_id, now)
            if old.energy_history
            else replace(old, archived_at=now, updated_at=now)
        )
        tx.equipment.update(retired, scope, expected_version=old.version)
    tx.equipment.add(
        EquipmentRecord(
            new_id,
            1,
            now,
            now,
            None,
            branch.id,
            item.title if item else record.title,
            type_record.id,
            None,
            installed,
            energy,
            old.id if old else None,
        ),
        scope,
    )
    return new_id
