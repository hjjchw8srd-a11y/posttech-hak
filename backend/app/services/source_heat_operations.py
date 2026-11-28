from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pandas as pd
from export_heat_operations import quality_data
from heat_leaderboard import month_bounds

from app.domain.common import (
    ConflictError,
    ForbiddenError,
    MaintenanceLogRecord,
    MaintenanceTypeRecord,
    NotFoundError,
    RoleCode,
    TaskRecord,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.forecasts import source_uuid
from app.schemas.heat_operations import (
    HeatActionDTO,
    HeatBranchOperationsDTO,
    HeatNetworkMoneyDTO,
    HeatQualityCaseDTO,
    HeatWorkDTO,
)
from app.services.catalogs import make_audit_record
from app.services.source_peers import peer_assessments
from app.services.source_readings import rows

ACTION_TITLES = {
    "regulate": "Проверить режим отопления и возможность регулировки",
    "measure": "Измерить температуру в договорной точке",
    "inspect_building": "Обследовать отопление внутри здания",
    "prepare_claim": "Проверить замеры и подготовить требование",
}
PAYMENT_ACTION = "source_heat_payment"
WORK_TYPE = "source_heat_review"


def rub(value) -> str | None:
    return f"{Decimal(str(value)):.2f}" if pd.notna(value) else None


@lru_cache(maxsize=12)
def monthly_quality(payload: bytes, month: str):
    _, end = month_bounds(month)
    with ZipFile(BytesIO(payload)) as archive:
        quality, drafts = quality_data(archive, end + "T00:00:00Z")
    selected = quality[quality.period_start.str.slice(0, 7).eq(month)]
    return selected.to_dict("records"), {row["episode_id"]: row for row in drafts}


@lru_cache(maxsize=12)
def monthly_bills(payload: bytes, month: str):
    start, end = month_bounds(month)
    with ZipFile(BytesIO(payload)) as archive:
        return {
            row["branch_id"]: row["cost_rub"]
            for row in rows(archive, "heat_intervals")
            if row["start_date"] == start
            and row["end_date"] == end
            and row["cost_status"] == "exact"
            and row["cost_rub"]
        }


def financial_decisions(snapshot) -> dict[str, dict]:
    return {
        row.after["episode_id"]: row.after
        for row in snapshot.audit_logs
        if row.action == PAYMENT_ACTION and row.after
    }


def case_dto(row, drafts, decisions):
    episode = row["episode_id"] if pd.notna(row["episode_id"]) else None
    draft = drafts.get(episode)
    decision = decisions.get(episode, {})
    return HeatQualityCaseDTO(
        contract_id=row["contract_id"],
        episode_id=episode,
        counterparty=row["counterparty"],
        period_start=row["period_start"],
        period_end=row["period_end"],
        hours=str(row["confirmed_hours"]) if pd.notna(row["confirmed_hours"]) else None,
        hourly_rate=rub(draft["rate_rub_per_hour"]) if draft else None,
        claim_rub=rub(row["claim_rub"]),
        received_rub=rub(decision.get("received_rub", row["received_rub"])),
        observation_count=row["observation_count"],
        status=decision.get("status", row["status"]),
        draft=(
            draft["draft_ru"]
            + "\n"
            + "\n".join(
                f"{m['start']} — {m['end']}: {m['measured_c']:g} °C, "
                f"график {m['expected_c']:.1f} °C"
                for m in draft["measurements"]
            )
            if draft
            else None
        ),
    )


def scoped_for_branch(auth, branch_id):
    return replace(auth.scope, allowed_branch_ids=auth.scope.allowed_branch_ids | {branch_id})


class SourceHeatOperations:
    def __init__(self, demo):
        self.demo = demo
        self.snapshot = demo.snapshot
        self.dataset = demo.dataset
        self.payload = demo._payload

    def branch_context(self, branch_id, month):
        self.demo._require_branch(branch_id)
        if not self.demo.has_operations:
            raise NotFoundError(
                "SOURCE_HEAT_UNAVAILABLE", "Для этого набора нет эксплуатационных данных."
            )
        _, end = month_bounds(month)
        if date.fromisoformat(end) > self.snapshot.generated_at.date():
            raise ValidationDomainError("MONTH_NOT_CLOSED", "Выберите закрытый месяц.")
        return self.demo._branches[branch_id]

    def engineers(self, region_id, snapshot):
        return [
            user
            for user in snapshot.users
            if user.active
            and user.role_code == RoleCode.MAINTENANCE
            and region_id in user.region_ids
        ]

    def work_dto(self, task: TaskRecord, snapshot) -> HeatWorkDTO:
        results = [row.outcome for row in snapshot.maintenance_logs if row.task_id == task.id]
        return HeatWorkDTO(
            id=task.id,
            branch_id=task.branch_id,
            source_id=self.demo._branches[task.branch_id][0]["branch_id"],
            month=task.occurrence_date.isoformat()[:7],
            title=task.title,
            assignee=next(
                user.display_name for user in snapshot.users if user.id == task.assigned_user_id
            ),
            due_at=task.due_at,
            status=task.status,
            result=results[-1] if results else None,
        )

    def tasks(self) -> list[HeatWorkDTO]:
        if not self.demo.has_operations:
            return []
        return [
            self.work_dto(task, self.snapshot)
            for task in reversed(self.snapshot.maintenance_tasks)
            if task.branch_id in self.demo._visible and task.archived_at is None
        ]

    def detail(self, branch_id, month) -> HeatBranchOperationsDTO:
        branch, location = self.branch_context(branch_id, month)
        key = branch["branch_id"]
        assessment = peer_assessments(self.payload, month).get(key)
        if assessment is None:
            raise NotFoundError("SOURCE_HEAT_UNAVAILABLE", "За этот месяц архивных данных нет.")
        quality, drafts = monthly_quality(self.payload, month)
        decisions = financial_decisions(self.snapshot)
        cases = [case_dto(row, drafts, decisions) for row in quality if row["branch_id"] == key]
        own_tasks = [
            task
            for task in self.snapshot.maintenance_tasks
            if task.branch_id == branch_id
            and task.occurrence_date.isoformat()[:7] == month
            and task.archived_at is None
        ]
        candidates = []
        if assessment.alert and assessment.payment_scheme in {"gcal_metered", "two_part_gcal"}:
            candidates.append(("regulate", None))
        for case in cases:
            if case.status in {"needs_measurements", "below_minimum_duration"}:
                candidates.append(("measure", None))
            elif case.status == "inspect_building":
                candidates.append(("inspect_building", None))
            elif case.status == "prepare_claim":
                candidates.append(("prepare_claim", case.episode_id))
        region = self.demo._uuid("region", location["region_code"])
        assigned = self.engineers(region, self.snapshot)
        actions = [
            HeatActionDTO(kind=kind, episode_id=episode, title=ACTION_TITLES[kind])
            for kind, episode in dict.fromkeys(candidates)
            if assigned
            and not any(
                task.id == self.task_id(branch_id, month, kind, episode) for task in own_tasks
            )
        ]
        return HeatBranchOperationsDTO(
            payment_scheme=assessment.payment_scheme,
            bill_rub=rub(monthly_bills(self.payload, month).get(key)),
            variable_savings_rub=assessment.excess_cost
            if assessment.alert or assessment.payment_scheme == "fixed_rent_all_inclusive"
            else None,
            quality=cases,
            actions=actions,
            tasks=[self.work_dto(task, self.snapshot) for task in own_tasks],
        )

    def task_id(self, branch_id, month, kind, episode):
        return self.demo._uuid("heat-task", f"{branch_id}/{month}/{kind}/{episode or ''}")

    def add_task(self, branch_id, month, body, request_id):
        branch, location = self.branch_context(branch_id, month)
        key = self.task_id(branch_id, month, body.kind, body.episode_id)
        auth = self.demo._auth
        scope = scoped_for_branch(auth, branch_id)
        if not any(task.id == key for task in self.snapshot.maintenance_tasks):
            allowed = self.detail(branch_id, month).actions
            if not any(
                action.kind == body.kind and action.episode_id == body.episode_id
                for action in allowed
            ):
                raise ValidationDomainError(
                    "HEAT_ACTION_UNAVAILABLE", "Для карточки это действие недоступно."
                )
        with self.demo._uow.transaction() as tx:
            latest = tx.snapshot()
            previous = next((task for task in latest.maintenance_tasks if task.id == key), None)
            if previous:
                return self.work_dto(previous, latest)
            if latest.meter_readings != self.snapshot.meter_readings:
                raise ConflictError(
                    "HEAT_BASIS_CHANGED", "Показания изменились. Обновите карточку."
                )
            region = self.demo._uuid("region", location["region_code"])
            engineers = self.engineers(region, latest)
            if not engineers:
                raise ValidationDomainError(
                    "HEAT_ENGINEER_UNAVAILABLE", "Для региона нет инженера."
                )
            now = datetime.now(UTC)
            type_id = self.demo._uuid("maintenance-type", WORK_TYPE)
            if not any(row.id == type_id for row in latest.maintenance_types):
                tx.maintenance_types.add(
                    MaintenanceTypeRecord(
                        type_id,
                        1,
                        now,
                        now,
                        None,
                        WORK_TYPE,
                        "Проверка отопления",
                        True,
                        None,
                    ),
                    scope,
                )
            task = tx.maintenance_tasks.add(
                TaskRecord(
                    key,
                    1,
                    now,
                    now,
                    None,
                    branch_id,
                    type_id,
                    ACTION_TITLES[body.kind],
                    engineers[0].id,
                    None,
                    now + timedelta(days=7),
                    TaskStatus.PLANNED,
                    None,
                    None,
                    date.fromisoformat(month + "-01"),
                ),
                scope,
            )
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="source_heat_task_created",
                    entity_type="maintenance_task",
                    entity_id=key,
                    before=None,
                    after={"source_id": branch["branch_id"], "kind": body.kind},
                    request_id=request_id,
                    now=now,
                )
            )
            return self.work_dto(task, tx.snapshot())

    def complete_task(self, task_id, result, request_id):
        auth = self.demo._auth
        with self.demo._uow.transaction() as tx:
            snapshot = tx.snapshot()
            task = next(
                (
                    item
                    for item in snapshot.maintenance_tasks
                    if item.id == task_id and item.archived_at is None
                ),
                None,
            )
            if task is None or task.branch_id not in self.demo._visible:
                raise NotFoundError("HEAT_TASK_NOT_FOUND", "Задача не найдена.")
            if not auth.scope.is_global and task.assigned_user_id != auth.user.id:
                raise ForbiddenError("HEAT_TASK_FORBIDDEN", "Задачу закрывает назначенный инженер.")
            if task.status == TaskStatus.COMPLETED:
                return self.work_dto(task, snapshot)
            scope = scoped_for_branch(auth, task.branch_id)
            now = datetime.now(UTC)
            updated = tx.maintenance_tasks.update(
                replace(task, status=TaskStatus.COMPLETED, updated_at=now),
                scope,
                expected_version=task.version,
            )
            tx.maintenance_logs.add(
                MaintenanceLogRecord(
                    uuid4(),
                    1,
                    now,
                    now,
                    None,
                    task.id,
                    now,
                    auth.user.id,
                    task.title,
                    result.strip(),
                ),
                scope,
            )
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="source_heat_task_completed",
                    entity_type="maintenance_task",
                    entity_id=task_id,
                    before={"status": task.status.value},
                    after={"status": "completed"},
                    request_id=request_id,
                    now=now,
                )
            )
            return self.work_dto(updated, tx.snapshot())

    def record_payment(self, branch_id, month, episode, body, request_id):
        self.branch_context(branch_id, month)
        auth = self.demo._auth
        if not auth.scope.is_global:
            raise ForbiddenError(
                "HEAT_PAYMENT_FORBIDDEN", "Финансовый статус меняет руководитель сети."
            )
        cases = self.detail(branch_id, month).quality
        case = next(
            (row for row in cases if row.episode_id == episode and row.claim_rub is not None), None
        )
        if case is None:
            raise NotFoundError("HEAT_CLAIM_NOT_FOUND", "Договорный эпизод не найден.")
        if (body.status == "received" and not 0 < body.amount <= Decimal(case.claim_rub)) or (
            body.status == "counterparty_confirmed" and body.amount != 0
        ):
            raise ValidationDomainError(
                "HEAT_PAYMENT_INVALID", "Проверьте сумму полученного перерасчёта."
            )
        with self.demo._uow.transaction() as tx:
            current = financial_decisions(tx.snapshot()).get(episode)
            edited = {
                "episode_id": episode,
                "status": body.status,
                "received_rub": rub(body.amount),
            }
            if current == edited:
                return case.model_copy(
                    update={"status": body.status, "received_rub": rub(body.amount)}
                )
            previous_status = current["status"] if current else "prepare_claim"
            expected_status = (
                "counterparty_confirmed" if previous_status == "prepare_claim" else "received"
            )
            if body.status != expected_status or previous_status == "received":
                raise ConflictError(
                    "HEAT_PAYMENT_STATUS",
                    "Сначала подтвердите требование, затем внесите получение.",
                )
            now = datetime.now(UTC)
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action=PAYMENT_ACTION,
                    entity_type="heat_claim",
                    entity_id=source_uuid(self.dataset.source_sha256, "episode", episode),
                    before=current,
                    after=edited,
                    request_id=request_id,
                    now=now,
                )
            )
            return case.model_copy(update={"status": body.status, "received_rub": rub(body.amount)})

    def totals(self, month, region_id, settlement_id, branch_id):
        if branch_id is not None:
            self.demo._require_branch(branch_id)
        visible = {
            self.demo._branches[key][0]["branch_id"]
            for key in self.demo._in_scope(region_id, settlement_id)
            if branch_id is None or key == branch_id
        }
        decisions = financial_decisions(self.snapshot)
        rows, drafts = (
            monthly_quality(self.payload, month) if self.demo.has_operations else ([], {})
        )
        cases = [case_dto(row, drafts, decisions) for row in rows if row["branch_id"] in visible]
        claims = [Decimal(row.claim_rub) for row in cases if row.claim_rub is not None]
        return HeatNetworkMoneyDTO(
            potential_claim_rub=rub(sum(claims, Decimal(0))) if claims else None,
            received_rub=rub(sum((Decimal(row.received_rub) for row in cases), Decimal(0)))
            if cases
            else None,
            assessed_contracts=len({row.contract_id for row in cases}),
        )
