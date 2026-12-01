from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    authorize_task_completion,
    resolve_scoped_branch_ids,
)
from app.domain.access_scope import AccessScope
from app.domain.clock import resolve_timezone
from app.domain.common import (
    ConflictError,
    CustomFieldEntityType,
    CustomFieldValueRecord,
    MaintenanceLogRecord,
    NotFoundError,
    NotificationKind,
    NotificationRecord,
    ReadSnapshot,
    RoleCode,
    StaleVersionError,
    TaskRecord,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork, UnitOfWorkTransaction
from app.schemas.branches import TaskDTO
from app.schemas.maintenance import (
    CompleteTaskDTO,
    MaintenanceLogDTO,
    NotificationDTO,
    TaskCreateDTO,
    TaskPatchDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    ListPage,
    MutationOutcome,
    apply_search_sort_paginate,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)
from app.services.custom_fields import (
    apply_custom_values_in_tx,
    assert_required_custom_fields_present,
)

DUE_REMINDER_LEAD_TIME = timedelta(days=7)

TASK_SORT_WHITELIST = {
    "due_at": lambda item: item.due_at,
    "status": lambda item: item.status.value,
}
LOG_SORT_WHITELIST = {
    "performed_at": lambda item: item.performed_at,
    "created_at": lambda item: item.created_at,
}
NOTIFICATION_SORT_WHITELIST = {
    "created_at": lambda item: item.created_at,
}


def task_with_workflow(task: TaskRecord, snapshot: ReadSnapshot) -> TaskDTO:
    linked = next(
        (r for r in snapshot.service_requests if r.data.get("task_id") == str(task.id)), None
    )
    return TaskDTO.from_record(task).model_copy(
        update={
            "workflow_request_id": linked.id if linked else None,
            "workflow_status": linked.data.get("work_status") if linked else None,
        }
    )


class MaintenanceService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_tasks(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        status: TaskStatus | None,
        from_at: datetime | None,
        to_at: datetime | None,
        assigned_user_id: UUID | None,
        contractor_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[TaskDTO]:
        authorize_role_action(auth.scope, PermissionAction.TASK_READ)
        from_utc = self._normalize_query_utc(from_at, "from")
        to_utc = self._normalize_query_utc(to_at, "to")
        if from_utc is not None and to_utc is not None and to_utc < from_utc:
            raise ValidationDomainError(
                "INVALID_DATE_RANGE",
                "Параметр to не может быть раньше from.",
            )

        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        mt_by_id = {mt.id: mt for mt in snapshot.maintenance_types}
        contractors_by_id = {c.id: c for c in snapshot.contractors}
        users_by_id = {u.id: u for u in snapshot.users}

        items: list[TaskRecord] = []
        for task in snapshot.maintenance_tasks:
            if not self._is_task_readable_in_scope(task, scoped_ids):
                continue
            if status is not None and task.status != status:
                continue
            if from_utc is not None and task.due_at < from_utc:
                continue
            if to_utc is not None and task.due_at >= to_utc:
                continue
            if assigned_user_id is not None and task.assigned_user_id != assigned_user_id:
                continue
            if contractor_id is not None and task.contractor_id != contractor_id:
                continue
            items.append(task)

        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                item.title,
                item.status.value,
                mt_by_id[item.maintenance_type_id].name
                if item.maintenance_type_id in mt_by_id
                else None,
                contractors_by_id[item.contractor_id].name
                if item.contractor_id is not None and item.contractor_id in contractors_by_id
                else None,
                users_by_id[item.assigned_user_id].display_name
                if item.assigned_user_id in users_by_id
                else None,
            ),
            sort=sort,
            sort_whitelist=TASK_SORT_WHITELIST,
            default_sort="due_at",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=lambda task: task_with_workflow(task, snapshot),
        )

    def get_task(self, auth: AuthenticatedContext, task_id: UUID) -> TaskDTO:
        authorize_role_action(auth.scope, PermissionAction.TASK_READ)
        task = next(
            (
                item
                for item in auth.snapshot.maintenance_tasks
                if item.id == task_id and item.archived_at is None
            ),
            None,
        )
        if task is None or not auth.scope.allows_branch_id(task.branch_id):
            raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
        branch_exists = any(
            b.id == task.branch_id and b.archived_at is None for b in auth.snapshot.branches
        )
        if not branch_exists:
            raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
        return task_with_workflow(task, auth.snapshot)

    def create_task(
        self,
        auth: AuthenticatedContext,
        payload: TaskCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[TaskDTO]:
        authorize_role_action(auth.scope, PermissionAction.TASK_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = TaskDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            branch = tx.branches.get(payload.branch_id, auth.scope, include_archived=False)
            if branch is None or not auth.scope.allows_branch_id(payload.branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            settlement = next(
                (
                    s
                    for s in snap.settlements
                    if s.id == branch.settlement_id and s.archived_at is None
                ),
                None,
            )
            if settlement is None:
                raise NotFoundError("NOT_FOUND", "Населённый пункт отделения не найден.")

            self._validate_maintenance_type(snap, payload.maintenance_type_id)
            if payload.contractor_id is not None:
                self._validate_contractor(snap, payload.contractor_id)
            self._validate_assignee(
                snap,
                payload.assigned_user_id,
                branch_id=branch.id,
                network_id=branch.network_id,
            )

            series_id = uuid4() if payload.recurrence_days is not None else None
            occurrence_date = self._compute_occurrence_date(payload.due_at, branch.timezone)
            task_id = uuid4()
            record = TaskRecord(
                id=task_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                branch_id=branch.id,
                maintenance_type_id=payload.maintenance_type_id,
                title=payload.title,
                assigned_user_id=payload.assigned_user_id,
                contractor_id=payload.contractor_id,
                due_at=payload.due_at,
                status=TaskStatus(payload.status),
                recurrence_days=payload.recurrence_days,
                series_id=series_id,
                occurrence_date=occurrence_date,
            )
            tx.maintenance_tasks.add(record, auth.scope)
            if payload.custom_values:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.TASK,
                    entity_id=task_id,
                    values=payload.custom_values,
                    scope=auth.scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.TASK,
                entity_id=task_id,
            )

            assignee = next(user for user in snap.users if user.id == record.assigned_user_id)
            if assignee.role_code == RoleCode.ENGINEER and record.status != TaskStatus.CANCELLED:
                from app.services.service_requests import ServiceRequestsService

                ServiceRequestsService.attach_task(tx, snap, auth.scope, record, auth.user.id, now)
            dto = task_with_workflow(record, tx.snapshot())
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="maintenance_task.create",
                    entity_type="maintenance_task",
                    entity_id=record.id,
                    before=None,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=record.version)

    def update_task(
        self,
        auth: AuthenticatedContext,
        task_id: UUID,
        payload: TaskPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[TaskDTO]:
        authorize_role_action(auth.scope, PermissionAction.TASK_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.maintenance_tasks.get(task_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
            branch = tx.branches.get(existing.branch_id, auth.scope, include_archived=False)
            if branch is None:
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия работы устарела.")
            if existing.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                raise ConflictError(
                    "TASK_ALREADY_CLOSED",
                    "Нельзя изменять или переоткрывать выполненную или отменённую работу.",
                )

            snap = tx.snapshot()
            settlement = next(
                (
                    s
                    for s in snap.settlements
                    if s.id == branch.settlement_id and s.archived_at is None
                ),
                None,
            )
            if settlement is None:
                raise NotFoundError("NOT_FOUND", "Населённый пункт отделения не найден.")

            fields_set = payload.model_fields_set
            new_mt_id = (
                payload.maintenance_type_id
                if "maintenance_type_id" in fields_set and payload.maintenance_type_id is not None
                else existing.maintenance_type_id
            )
            if new_mt_id != existing.maintenance_type_id:
                self._validate_maintenance_type(snap, new_mt_id)

            new_contractor_id = (
                payload.contractor_id if "contractor_id" in fields_set else existing.contractor_id
            )
            if new_contractor_id is not None and new_contractor_id != existing.contractor_id:
                self._validate_contractor(snap, new_contractor_id)

            new_assignee_id = (
                payload.assigned_user_id
                if "assigned_user_id" in fields_set and payload.assigned_user_id is not None
                else existing.assigned_user_id
            )
            if new_assignee_id != existing.assigned_user_id:
                self._validate_assignee(
                    snap,
                    new_assignee_id,
                    branch_id=branch.id,
                    network_id=branch.network_id,
                )

            new_title = (
                payload.title
                if "title" in fields_set and payload.title is not None
                else existing.title
            )
            new_due_at = (
                payload.due_at
                if "due_at" in fields_set and payload.due_at is not None
                else existing.due_at
            )
            new_status = (
                TaskStatus(payload.status)
                if "status" in fields_set and payload.status is not None
                else existing.status
            )

            if "recurrence_days" in fields_set:
                new_recurrence_days = payload.recurrence_days
                new_series_id = (
                    (existing.series_id or uuid4()) if new_recurrence_days is not None else None
                )
            else:
                new_recurrence_days = existing.recurrence_days
                new_series_id = existing.series_id

            new_occurrence_date = self._compute_occurrence_date(new_due_at, branch.timezone)
            if new_series_id is not None and any(
                t.id != task_id
                and t.archived_at is None
                and t.series_id == new_series_id
                and t.occurrence_date == new_occurrence_date
                for t in snap.maintenance_tasks
            ):
                raise ConflictError(
                    "DUPLICATE_TASK_OCCURRENCE",
                    "Вхождение периодической работы на эту дату уже существует.",
                )

            if any(
                str(r.data.get("task_id")) == str(existing.id)
                for r in tx.snapshot().service_requests
            ):
                raise ConflictError(
                    "WORKFLOW_REQUIRED", "Управляйте работой из карточки связанной заявки."
                )
            before_dict = TaskDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                maintenance_type_id=new_mt_id,
                title=new_title,
                assigned_user_id=new_assignee_id,
                contractor_id=new_contractor_id,
                due_at=new_due_at,
                status=new_status,
                recurrence_days=new_recurrence_days,
                series_id=new_series_id,
                occurrence_date=new_occurrence_date,
                updated_at=now,
            )
            updated = tx.maintenance_tasks.update(
                candidate, auth.scope, expected_version=expected_version
            )
            if "custom_values" in fields_set and payload.custom_values is not None:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.TASK,
                    entity_id=task_id,
                    values=payload.custom_values,
                    scope=auth.scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.TASK,
                entity_id=task_id,
            )

            if new_status == TaskStatus.CANCELLED:
                self._close_task_notifications(tx, auth.scope, task_id, now)

            dto = TaskDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="maintenance_task.update",
                    entity_type="maintenance_task",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_task(
        self,
        auth: AuthenticatedContext,
        task_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.TASK_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.maintenance_tasks.get(task_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия работы устарела.")
            snap = tx.snapshot()
            has_logs = any(
                log.task_id == task_id and log.archived_at is None for log in snap.maintenance_logs
            )
            if existing.status == TaskStatus.COMPLETED or has_logs:
                raise ConflictError(
                    "TASK_IN_USE",
                    "Нельзя архивировать выполненную работу или работу с записями журнала.",
                )

            if any(
                str(r.data.get("task_id")) == str(existing.id)
                for r in tx.snapshot().service_requests
            ):
                raise ConflictError(
                    "WORKFLOW_REQUIRED", "Управляйте работой из карточки связанной заявки."
                )
            before_dict = TaskDTO.from_record(existing).model_dump(mode="json")
            archived = tx.maintenance_tasks.archive(
                task_id, auth.scope, expected_version=expected_version, archived_at=now
            )
            self._close_task_notifications(tx, auth.scope, task_id, now)
            after_dict = TaskDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="maintenance_task.archive",
                    entity_type="maintenance_task",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def complete_task(
        self,
        auth: AuthenticatedContext,
        task_id: UUID,
        payload: CompleteTaskDTO,
        *,
        expected_version: int,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[TaskDTO]:
        authorize_role_action(auth.scope, PermissionAction.TASK_COMPLETE)
        authorize_role_action(auth.scope, PermissionAction.LOG_APPEND)
        request_hash = hash_request_payload(
            {"task_id": str(task_id), **payload.model_dump(mode="json")}
        )

        with self._uow.transaction() as tx:
            existing = tx.maintenance_tasks.get(task_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
            branch = tx.branches.get(existing.branch_id, auth.scope, include_archived=False)
            if branch is None:
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            authorize_task_completion(auth.scope, existing)

            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = TaskDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            if existing.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
                raise ConflictError(
                    "TASK_ALREADY_CLOSED",
                    "Работа уже завершена или отменена.",
                )
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия работы устарела.")

            if any(
                str(r.data.get("task_id")) == str(existing.id)
                for r in tx.snapshot().service_requests
            ):
                raise ConflictError(
                    "WORKFLOW_REQUIRED", "Управляйте работой из карточки связанной заявки."
                )
            before_dict = TaskDTO.from_record(existing).model_dump(mode="json")
            completed_candidate = replace(
                existing,
                status=TaskStatus.COMPLETED,
                updated_at=now,
            )
            completed = tx.maintenance_tasks.update(
                completed_candidate, auth.scope, expected_version=expected_version
            )

            log_record = MaintenanceLogRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                task_id=existing.id,
                performed_at=payload.performed_at,
                author_user_id=auth.user.id,
                note=payload.note,
                outcome=payload.outcome,
            )
            tx.maintenance_logs.add(log_record, auth.scope)

            self._close_task_notifications(tx, auth.scope, existing.id, now)

            if existing.recurrence_days is not None and existing.recurrence_days > 0:
                snap = tx.snapshot()
                next_due_at = existing.due_at + timedelta(days=existing.recurrence_days)
                next_occ_date = self._compute_occurrence_date(next_due_at, branch.timezone)
                series_id = existing.series_id or uuid4()
                if any(
                    t.archived_at is None
                    and t.series_id == series_id
                    and t.occurrence_date == next_occ_date
                    for t in snap.maintenance_tasks
                ):
                    raise ConflictError(
                        "DUPLICATE_TASK_OCCURRENCE",
                        "Следующее вхождение периодической работы уже существует.",
                    )
                next_task_id = uuid4()
                next_task = TaskRecord(
                    id=next_task_id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    branch_id=existing.branch_id,
                    maintenance_type_id=existing.maintenance_type_id,
                    title=existing.title,
                    assigned_user_id=existing.assigned_user_id,
                    contractor_id=existing.contractor_id,
                    due_at=next_due_at,
                    status=TaskStatus.PLANNED,
                    recurrence_days=existing.recurrence_days,
                    series_id=series_id,
                    occurrence_date=next_occ_date,
                )
                tx.maintenance_tasks.add(next_task, auth.scope)
                self._copy_task_custom_values(tx, snap, existing.id, next_task_id, auth.scope, now)

            dto = TaskDTO.from_record(completed)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="maintenance_task.complete",
                    entity_type="maintenance_task",
                    entity_id=completed.id,
                    before=before_dict,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=200,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=completed.version)

    def list_task_logs(
        self,
        auth: AuthenticatedContext,
        task_id: UUID,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[MaintenanceLogDTO]:
        authorize_role_action(auth.scope, PermissionAction.LOG_READ)
        snapshot = auth.snapshot
        task = next(
            (
                item
                for item in snapshot.maintenance_tasks
                if item.id == task_id and item.archived_at is None
            ),
            None,
        )
        if task is None or not auth.scope.allows_branch_id(task.branch_id):
            raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")
        branch_exists = any(
            b.id == task.branch_id and b.archived_at is None for b in snapshot.branches
        )
        if not branch_exists:
            raise NotFoundError("NOT_FOUND", "Работа не найдена или недоступна.")

        items = [
            item
            for item in snapshot.maintenance_logs
            if item.archived_at is None and item.task_id == task_id
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.note, item.outcome),
            sort=sort,
            sort_whitelist=LOG_SORT_WHITELIST,
            default_sort="performed_at",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=MaintenanceLogDTO.from_record,
        )

    def list_notifications(
        self,
        auth: AuthenticatedContext,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> ListPage[NotificationDTO]:
        authorize_role_action(auth.scope, PermissionAction.NOTIFICATION_READ)
        snapshot = self._ensure_due_notifications_for_user(auth, now)
        scoped_ids = resolve_scoped_branch_ids(auth.scope, snapshot, include_archived=False)
        task_by_id = {t.id: t for t in snapshot.maintenance_tasks if t.archived_at is None}
        items = [
            item
            for item in snapshot.notifications
            if item.archived_at is None
            and item.recipient_id == auth.user.id
            and item.task_id in task_by_id
            and self._is_task_notifiable_for_user(task_by_id[item.task_id], auth.scope, scoped_ids)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                item.kind.value,
                item.occurrence_date.isoformat(),
                task_by_id[item.task_id].title,
            ),
            sort=sort,
            sort_whitelist=NOTIFICATION_SORT_WHITELIST,
            default_sort="created_at",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=NotificationDTO.from_record,
        )

    def mark_notification_read(
        self,
        auth: AuthenticatedContext,
        notification_id: UUID,
        *,
        expected_version: int,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[NotificationDTO]:
        authorize_role_action(auth.scope, PermissionAction.NOTIFICATION_MARK_READ)
        request_hash = hash_request_payload({"notification_id": str(notification_id)})

        with self._uow.transaction() as tx:
            existing = tx.notifications.get(notification_id, auth.scope, include_archived=False)
            if existing is None or existing.recipient_id != auth.user.id:
                raise NotFoundError("NOT_FOUND", "Уведомление не найдено или недоступно.")

            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = NotificationDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия уведомления устарела.")

            before_dict = NotificationDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                read_at=existing.read_at if existing.read_at is not None else now,
                updated_at=now,
            )
            updated = tx.notifications.update(
                candidate, auth.scope, expected_version=expected_version
            )
            dto = NotificationDTO.from_record(updated)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="notification.read",
                    entity_type="notification",
                    entity_id=updated.id,
                    before=before_dict,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=200,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def _ensure_due_notifications_for_user(
        self,
        auth: AuthenticatedContext,
        now: datetime,
    ) -> ReadSnapshot:
        snapshot = auth.snapshot
        candidates = self._missing_notification_records(snapshot, auth.scope, now)
        if not candidates:
            return snapshot

        with self._uow.transaction() as tx:
            locked_snapshot = tx.snapshot()
            to_create = self._missing_notification_records(locked_snapshot, auth.scope, now)
            if not to_create:
                return locked_snapshot
            for notif in to_create:
                tx.notifications.add(notif, auth.scope)
            tx.commit()
            return tx.snapshot()

    def _missing_notification_records(
        self,
        snapshot: ReadSnapshot,
        scope: AccessScope,
        now: datetime,
    ) -> list[NotificationRecord]:
        scoped_ids = resolve_scoped_branch_ids(scope, snapshot, include_archived=False)
        existing_keys = {
            (n.task_id, n.occurrence_date, n.kind, n.recipient_id) for n in snapshot.notifications
        }
        due_cutoff = now + DUE_REMINDER_LEAD_TIME
        created: list[NotificationRecord] = []

        for task in sorted(
            snapshot.maintenance_tasks, key=lambda item: (item.due_at, str(item.id))
        ):
            if not self._is_task_notifiable_for_user(task, scope, scoped_ids):
                continue
            if task.status not in (TaskStatus.PLANNED, TaskStatus.IN_PROGRESS):
                continue
            if task.due_at > due_cutoff:
                continue

            kind = NotificationKind.OVERDUE if task.due_at < now else NotificationKind.DUE
            key = (task.id, task.occurrence_date, kind, scope.user_id)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            created.append(
                NotificationRecord(
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    recipient_id=scope.user_id,
                    task_id=task.id,
                    occurrence_date=task.occurrence_date,
                    kind=kind,
                    read_at=None,
                )
            )
        return created

    @staticmethod
    def _close_task_notifications(
        tx: UnitOfWorkTransaction,
        actor_scope: AccessScope,
        task_id: UUID,
        now: datetime,
    ) -> None:
        snap = tx.snapshot()
        for notif in snap.notifications:
            if notif.archived_at is None and notif.task_id == task_id and notif.read_at is None:
                recipient_scope = replace(actor_scope, user_id=notif.recipient_id)
                tx.notifications.update(
                    replace(notif, read_at=now, updated_at=now),
                    recipient_scope,
                    expected_version=notif.version,
                )

    @staticmethod
    def _copy_task_custom_values(
        tx: UnitOfWorkTransaction,
        snapshot: ReadSnapshot,
        source_task_id: UUID,
        target_task_id: UUID,
        scope: AccessScope,
        now: datetime,
    ) -> None:
        active_defs = {
            defn.id
            for defn in snapshot.custom_field_definitions
            if defn.archived_at is None
            and defn.active
            and defn.entity_type == CustomFieldEntityType.TASK
        }
        for val in snapshot.custom_field_values:
            if (
                val.archived_at is None
                and val.entity_id == source_task_id
                and val.definition_id in active_defs
            ):
                tx.custom_field_values.add(
                    CustomFieldValueRecord(
                        id=uuid4(),
                        version=1,
                        created_at=now,
                        updated_at=now,
                        archived_at=None,
                        definition_id=val.definition_id,
                        entity_id=target_task_id,
                        value=val.value,
                    ),
                    scope,
                )

    @staticmethod
    def _is_task_readable_in_scope(
        task: TaskRecord,
        scoped_branch_ids: frozenset[UUID],
    ) -> bool:
        return task.archived_at is None and task.branch_id in scoped_branch_ids

    @classmethod
    def _is_task_notifiable_for_user(
        cls,
        task: TaskRecord,
        scope: AccessScope,
        scoped_branch_ids: frozenset[UUID],
    ) -> bool:
        if not cls._is_task_readable_in_scope(task, scoped_branch_ids):
            return False
        return not (
            scope.role_code in (RoleCode.EMPLOYEE, RoleCode.ENGINEER)
            and task.assigned_user_id != scope.user_id
        )

    @staticmethod
    def _compute_occurrence_date(due_at: datetime, timezone_name: str) -> date:
        return due_at.astimezone(resolve_timezone(timezone_name)).date()

    @staticmethod
    def _normalize_query_utc(value: datetime | None, field_name: str) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValidationDomainError(
                "INVALID_TIMESTAMP",
                f"Параметр {field_name} должен включать часовой пояс (UTC).",
            )
        return value.astimezone(UTC)

    @staticmethod
    def _validate_maintenance_type(snapshot: ReadSnapshot, maintenance_type_id: UUID) -> None:
        mt = next(
            (item for item in snapshot.maintenance_types if item.id == maintenance_type_id),
            None,
        )
        if mt is None:
            raise NotFoundError("NOT_FOUND", "Вид работ не найден.")
        if mt.archived_at is not None or not mt.active:
            raise ConflictError(
                "CATALOG_INACTIVE",
                "Нельзя использовать архивный или отключённый вид работ.",
            )

    @staticmethod
    def _validate_contractor(snapshot: ReadSnapshot, contractor_id: UUID) -> None:
        contractor = next(
            (item for item in snapshot.contractors if item.id == contractor_id),
            None,
        )
        if contractor is None:
            raise NotFoundError("NOT_FOUND", "Подрядчик не найден.")
        if contractor.archived_at is not None:
            raise ConflictError(
                "CATALOG_INACTIVE",
                "Нельзя назначить архивного подрядчика.",
            )

    @staticmethod
    def _validate_assignee(
        snapshot: ReadSnapshot,
        user_id: UUID,
        *,
        branch_id: UUID,
        network_id: UUID | None,
    ) -> None:
        user = next((item for item in snapshot.users if item.id == user_id), None)
        if user is None or user.archived_at is not None or not user.active:
            raise ValidationDomainError(
                "INVALID_ASSIGNEE",
                "Назначенный пользователь не найден или отключён.",
            )
        if not (
            (user.role_code == RoleCode.EMPLOYEE and user.primary_branch_id == branch_id)
            or (
                user.role_code in (RoleCode.NETWORK_OWNER, RoleCode.ENGINEER)
                and network_id is not None
                and user.network_id == network_id
                and (user.role_code == RoleCode.NETWORK_OWNER or branch_id in user.branch_ids)
            )
        ):
            raise ValidationDomainError(
                "USER_OUT_OF_SCOPE", "Пользователь может выполнять работы только в своей области."
            )
