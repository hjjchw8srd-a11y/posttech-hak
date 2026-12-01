from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from app.domain.access import authorize_branch_access
from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.clock import resolve_timezone
from app.domain.common import (
    ConflictError,
    CustomFieldEntityType,
    ForbiddenError,
    MaintenanceLogRecord,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    ServiceRequestRecord,
    StaleVersionError,
    TaskRecord,
    TaskStatus,
    ValidationDomainError,
    freeze_mapping,
    thaw_value,
)
from app.domain.repository import UnitOfWork
from app.domain.service_costs import ensure_work_services_resource
from app.schemas.service_requests import (
    RequestCommandDTO,
    RequestCreateDTO,
    RequestData,
    RequestEvent,
    ServiceReceipt,
    ServiceRequestDTO,
    ServiceRequestListDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import hash_request_payload, make_audit_record, make_idempotency_record
from app.services.custom_fields import (
    apply_custom_values_in_tx,
    assert_required_custom_fields_present,
)


def request_dto(record: ServiceRequestRecord) -> ServiceRequestDTO:
    return ServiceRequestDTO(
        id=record.id,
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
        archived_at=record.archived_at,
        branch_id=record.branch_id,
        author_id=record.author_id,
        title=record.title,
        equipment_id=record.equipment_id,
        data=RequestData.model_validate(thaw_value(record.data)),
    )


def workflow_scope(auth: AuthenticatedContext, snapshot: ReadSnapshot) -> AccessScope:
    user = next(
        (u for u in snapshot.users if u.id == auth.user.id and u.active and u.archived_at is None),
        None,
    )
    if user is None or user.role_code not in (RoleCode.ENGINEER, RoleCode.NETWORK_OWNER):
        raise ForbiddenError("FORBIDDEN", "Недостаточно прав для работы с заявками.")
    return build_access_scope(user, snapshot)


def request_record(
    snapshot: ReadSnapshot, scope: AccessScope, request_id: UUID
) -> ServiceRequestRecord:
    item = next(
        (r for r in snapshot.service_requests if r.id == request_id and r.archived_at is None), None
    )
    if item is None:
        raise NotFoundError("NOT_FOUND", "Заявка не найдена или недоступна.")
    authorize_branch_access(scope, item.branch_id)
    if not any(b.id == item.branch_id and b.archived_at is None for b in snapshot.branches):
        raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
    return item


def eligible_engineers(
    snapshot: ReadSnapshot, scope: AccessScope, branch_id: UUID | None = None
) -> list[dict]:
    branches = {
        b.id: b for b in snapshot.branches if b.archived_at is None and scope.allows_branch_id(b.id)
    }
    result = []
    for user in snapshot.users:
        if user.role_code != RoleCode.ENGINEER or not user.active or user.archived_at is not None:
            continue
        ids = [
            bid
            for bid in user.branch_ids
            if bid in branches and branches[bid].network_id == user.network_id
        ]
        if ids and (branch_id is None or branch_id in ids):
            result.append({"id": user.id, "display_name": user.display_name, "branch_ids": ids})
    return result


class ServiceRequestsService:
    def __init__(self, uow: UnitOfWork):
        self.uow = uow

    def list(
        self,
        auth,
        branch_id=None,
        q="",
        work_only=False,
        limit=30,
        offset=0,
        view="all",
        month=None,
        unread_only=False,
        equipment_id=None,
    ):
        snapshot = auth.snapshot
        scope = workflow_scope(auth, snapshot)
        if branch_id:
            authorize_branch_access(scope, branch_id)
        active = {b.id: b for b in snapshot.branches if b.archived_at is None}
        equipment = {e.id: e.name for e in snapshot.equipment}
        query = q.strip().casefold()
        items = [
            r
            for r in snapshot.service_requests
            if r.archived_at is None
            and r.branch_id in active
            and scope.allows_branch_id(r.branch_id)
            and (branch_id is None or r.branch_id == branch_id)
            and (not work_only or r.data.get("task_id"))
            and (work_only or unread_only or r.data.get("origin", "request") != "direct")
            and (
                not query
                or query
                in " ".join(
                    (
                        r.title,
                        active[r.branch_id].postal_code,
                        active[r.branch_id].address,
                        equipment.get(r.equipment_id, ""),
                    )
                ).casefold()
            )
        ]
        if equipment_id:
            items = [r for r in items if r.equipment_id == equipment_id]
        if unread_only:
            items = [
                r
                for r in items
                if any(
                    str(scope.user_id) in event.get("recipients", ())
                    and str(scope.user_id) not in event.get("read_by", ())
                    for event in r.data.get("events", ())
                )
            ]
        if work_only and scope.role_code == RoleCode.ENGINEER:
            items = [r for r in items if str(r.data.get("assigned_user_id")) == str(scope.user_id)]
        views = {
            "pending": lambda r: r.data.get("status") in ("submitted", "clarification"),
            "accepted": lambda r: (
                r.data.get("status") == "accepted" and r.data.get("work_status") != "completed"
            ),
            "closed": lambda r: (
                r.data.get("status") == "rejected" or r.data.get("work_status") == "completed"
            ),
            "active": lambda r: r.data.get("work_status") != "completed",
            "completed": lambda r: r.data.get("work_status") == "completed",
        }
        if view in views:
            items = [r for r in items if views[view](r)]
        if month:
            items = [
                r
                for r in items
                if r.data.get("due_at")
                and datetime.fromisoformat(str(r.data["due_at"]).replace("Z", "+00:00"))
                .astimezone(resolve_timezone(active[r.branch_id].timezone))
                .strftime("%Y-%m")
                == month
            ]
        items.sort(key=lambda r: (r.updated_at, str(r.id)), reverse=True)
        if month:
            items.sort(key=lambda r: str(r.data.get("due_at", "")))
        return ServiceRequestListDTO(
            items=[request_dto(r) for r in items[offset : offset + limit]],
            total=len(items),
            limit=limit,
            offset=offset,
        )

    def get(self, auth: AuthenticatedContext, request_id: UUID) -> ServiceRequestDTO:
        scope = workflow_scope(auth, auth.snapshot)
        return request_dto(request_record(auth.snapshot, scope, request_id))

    def create(self, auth, payload: RequestCreateDTO, key, now, request_id):
        route = "POST /service-requests"
        digest = hash_request_payload(payload.model_dump(mode="json"))
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = workflow_scope(auth, snapshot)
            authorize_branch_access(scope, payload.branch_id)
            branch = tx.branches.get(payload.branch_id, scope)
            if branch is None:
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
            replay = tx.find_or_check_idempotency(auth.user.id, route, str(key), digest)
            if replay:
                return ServiceRequestDTO.model_validate(dict(replay.response))
            record = self.create_in_tx(tx, snapshot, scope, payload, now)
            return self.commit_response(tx, auth, record, None, route, digest, key, request_id, now)

    @staticmethod
    def attach_task(tx, snapshot, scope, task, author_id, now):
        assignee = next(user for user in snapshot.users if user.id == task.assigned_user_id)
        data = RequestData(
            description=task.title,
            origin="direct",
            status="accepted",
            task_id=task.id,
            assigned_user_id=assignee.id,
            assigned_user_name=assignee.display_name,
            work_status="in_progress" if task.status == TaskStatus.IN_PROGRESS else "assigned",
            due_at=task.due_at,
        )
        data = ServiceRequestsService.event(
            data,
            snapshot,
            scope,
            task.branch_id,
            author_id,
            "Работа назначена руководителем",
            now,
            assignee.id,
        )
        record = ServiceRequestRecord(
            uuid4(),
            1,
            now,
            now,
            None,
            task.branch_id,
            author_id,
            task.title,
            None,
            freeze_mapping(data.model_dump(mode="json")),
        )
        tx.service_requests.add(record, scope)
        return record

    @classmethod
    def create_in_tx(
        cls,
        tx,
        snapshot,
        scope,
        payload: RequestCreateDTO,
        now,
        *,
        record_id=None,
        plan_id=None,
        plan_index=None,
        incident_id=None,
    ):
        authorize_branch_access(scope, payload.branch_id)
        if payload.equipment_id and not any(
            e.id == payload.equipment_id
            and e.branch_id == payload.branch_id
            and e.archived_at is None
            for e in snapshot.equipment
        ):
            raise ValidationDomainError(
                "INVALID_EQUIPMENT", "Оборудование не относится к выбранному ОПС."
            )
        if payload.priority == "emergency" and not payload.urgency_reason:
            raise ValidationDomainError(
                "URGENCY_REASON_REQUIRED", "Укажите причину аварийной срочности."
            )
        data = RequestData(
            description=payload.description,
            priority=payload.priority,
            urgency_reason=payload.urgency_reason,
            engineering_plan_id=plan_id,
            engineering_plan_index=plan_index,
            telemetry_incident_id=incident_id,
        )
        data = cls.event(
            data, snapshot, scope, payload.branch_id, scope.user_id, "Заявка создана", now
        )
        record = ServiceRequestRecord(
            record_id or uuid4(),
            1,
            now,
            now,
            None,
            payload.branch_id,
            scope.user_id,
            payload.title,
            payload.equipment_id,
            freeze_mapping(data.model_dump(mode="json")),
        )
        return tx.service_requests.add(record, scope)

    def command(
        self, auth, item_id, payload: RequestCommandDTO, expected_version, key, now, request_id
    ):
        route = f"POST /service-requests/{item_id}/actions"
        digest = hash_request_payload(payload.model_dump(mode="json"))
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            scope = workflow_scope(auth, snapshot)
            record = request_record(snapshot, scope, item_id)
            replay = tx.find_or_check_idempotency(auth.user.id, route, str(key), digest)
            if replay:
                return ServiceRequestDTO.model_validate(dict(replay.response))
            if record.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Заявка изменилась. Обновите карточку.")
            data = RequestData.model_validate(thaw_value(record.data))
            action = payload.action
            if action in ("propose_cost", "approve_cost", "reject_cost", "record_payment"):
                self.cost_action(tx, snapshot, scope, record, data, payload, now)
                labels = {
                    "propose_cost": "Предложена стоимость услуги",
                    "approve_cost": "Стоимость согласована",
                    "reject_cost": "Стоимость отклонена",
                    "record_payment": "Квитанция учтена в расходах",
                }
                text = labels[action]
                if payload.amount_rub is not None:
                    text += ": " + payload.amount_rub + " ₽"
                if payload.note:
                    text += ". " + payload.note
                data = self.event(
                    data,
                    snapshot,
                    scope,
                    record.branch_id,
                    auth.user.id,
                    text,
                    now,
                    data.assigned_user_id,
                )
            elif action == "read":
                data.events = tuple(
                    e.model_copy(update={"read_by": tuple(set(e.read_by) | {auth.user.id})})
                    if auth.user.id in e.recipients
                    else e
                    for e in data.events
                )
            elif action in ("accept", "clarify", "reject"):
                self.owner(scope)
                if data.status not in ("submitted", "clarification"):
                    self.invalid()
                if action == "accept":
                    self.accept(tx, snapshot, scope, record, data, payload, now)
                    text = "Заявка принята, работа назначена"
                else:
                    self.note_required(payload.note)
                    data.status = "clarification" if action == "clarify" else "rejected"
                    text = (
                        ("Нужно уточнение" if action == "clarify" else "Заявка отклонена")
                        + ": "
                        + payload.note
                    )
                data = self.event(
                    data,
                    snapshot,
                    scope,
                    record.branch_id,
                    auth.user.id,
                    text,
                    now,
                    record.author_id,
                )
            elif action == "resubmit":
                if record.author_id != auth.user.id or data.status != "clarification":
                    self.invalid()
                self.note_required(payload.description)
                data.description = payload.description
                data.status = "submitted"
                data = self.event(
                    data,
                    snapshot,
                    scope,
                    record.branch_id,
                    auth.user.id,
                    "Заявка дополнена и отправлена повторно",
                    now,
                )
            else:
                self.work_action(tx, snapshot, scope, record, data, payload, now)
                labels = {
                    "start": "Работа начата",
                    "wait": "Работа ожидает продолжения",
                    "resume": "Работа возобновлена",
                    "save": "Результат сохранён",
                    "submit": "Работа отправлена на проверку",
                    "return": "Работа возвращена на доработку",
                    "finish": "Результат принят, работа завершена",
                }
                text = labels[action] + (": " + payload.note if payload.note else "")
                data = self.event(
                    data,
                    snapshot,
                    scope,
                    record.branch_id,
                    auth.user.id,
                    text,
                    now,
                    data.assigned_user_id,
                )
            candidate = replace(
                record, updated_at=now, data=freeze_mapping(data.model_dump(mode="json"))
            )
            updated = tx.service_requests.update(
                candidate, scope, expected_version=expected_version
            )
            return self.commit_response(
                tx, auth, updated, record, route, digest, key, request_id, now
            )

    def accept(self, tx, snapshot, scope, record, data, payload, now):
        assignees = eligible_engineers(snapshot, scope, record.branch_id)
        assignee = payload.assigned_user_id
        if assignee not in {u["id"] for u in assignees}:
            raise ValidationDomainError(
                "INVALID_ASSIGNEE", "Выберите инженера, назначенного на этот ОПС."
            )
        maintenance_type = next(
            (
                t
                for t in snapshot.maintenance_types
                if t.id == payload.maintenance_type_id and t.active and t.archived_at is None
            ),
            None,
        )
        if maintenance_type is None or payload.due_at is None:
            raise ValidationDomainError("WORK_PARAMETERS_REQUIRED", "Укажите вид работы и срок.")
        branch = next(b for b in snapshot.branches if b.id == record.branch_id)
        task = TaskRecord(
            uuid4(),
            1,
            now,
            now,
            None,
            branch.id,
            maintenance_type.id,
            record.title,
            assignee,
            None,
            payload.due_at,
            TaskStatus.PLANNED,
            None,
            None,
            payload.due_at.astimezone(resolve_timezone(branch.timezone)).date(),
        )
        tx.maintenance_tasks.add(task, scope)
        if payload.custom_values:
            apply_custom_values_in_tx(
                tx,
                entity_type=CustomFieldEntityType.TASK,
                entity_id=task.id,
                values=payload.custom_values,
                scope=scope,
                now=now,
            )
        assert_required_custom_fields_present(
            tx, entity_type=CustomFieldEntityType.TASK, entity_id=task.id
        )

        data.status = "accepted"
        data.task_id = task.id
        data.assigned_user_id = assignee
        data.assigned_user_name = next(
            user["display_name"] for user in assignees if user["id"] == assignee
        )
        data.due_at = payload.due_at
        data.work_status = "assigned"

    def work_action(self, tx, snapshot, scope, record, data, payload, now):
        if data.status != "accepted" or data.task_id is None:
            self.invalid()
        action = payload.action
        if action in ("return", "finish"):
            self.owner(scope)
            if data.work_status != "review":
                self.invalid()
        elif scope.role_code != RoleCode.ENGINEER or data.assigned_user_id != scope.user_id:
            raise ForbiddenError("FORBIDDEN", "Выполнять работу может только назначенный инженер.")
        allowed = {
            "start": ("assigned",),
            "wait": ("in_progress",),
            "resume": ("waiting",),
            "save": ("in_progress", "waiting"),
            "submit": ("in_progress",),
            "return": ("review",),
            "finish": ("review",),
        }
        if data.work_status not in allowed.get(action, ()):
            self.invalid()
        for field in ("result", "materials", "measurements", "minutes_spent"):
            value = getattr(payload, field)
            if value is not None:
                setattr(data, field, value)
        if data.engineering_plan_id and action in ("save", "submit"):
            if payload.actual_cost_rub is not None:
                data.actual_cost_rub = payload.actual_cost_rub
            if payload.commissioned_on is not None:
                branch = next(b for b in snapshot.branches if b.id == record.branch_id)
                if (
                    payload.commissioned_on
                    > now.astimezone(resolve_timezone(branch.timezone)).date()
                ):
                    raise ValidationDomainError("FUTURE_WORK", "Дата выполнения ещё не наступила.")
                data.commissioned_on = payload.commissioned_on
        transitions = {
            "start": "in_progress",
            "wait": "waiting",
            "resume": "in_progress",
            "submit": "review",
            "return": "in_progress",
            "finish": "completed",
        }
        if action == "wait":
            self.note_required(payload.note)
            if payload.resume_at is None or payload.resume_at <= now:
                raise ValidationDomainError(
                    "RESUME_DATE_REQUIRED", "Укажите будущую дату продолжения."
                )
            data.wait_reason, data.resume_at = payload.note, payload.resume_at
        if action == "return":
            self.note_required(payload.note)
        if action == "submit":
            self.note_required(data.result)
            if data.engineering_plan_id and (
                data.commissioned_on is None or data.actual_cost_rub is None
            ):
                raise ValidationDomainError(
                    "WORK_FACT_REQUIRED", "Укажите фактические расходы и дату."
                )
        if action in transitions:
            data.work_status = transitions[action]
        task = tx.maintenance_tasks.get(data.task_id, scope)
        if task is None:
            raise NotFoundError("NOT_FOUND", "Связанная работа недоступна.")
        status = TaskStatus.COMPLETED if action == "finish" else TaskStatus.IN_PROGRESS
        if task.status != status:
            tx.maintenance_tasks.update(
                replace(task, updated_at=now, status=status), scope, expected_version=task.version
            )
        if action == "finish":
            if data.engineering_plan_id:
                from app.services.engineering_plans import confirm_installation

                data.installed_equipment_id = confirm_installation(
                    tx, snapshot, scope, record, data, now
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
                    data.assigned_user_id,
                    data.result,
                    "Принято руководителем",
                ),
                scope,
            )

        if action == "finish" and task.recurrence_days:
            from app.services.maintenance import MaintenanceService

            branch = next(b for b in snapshot.branches if b.id == task.branch_id)
            due = task.due_at + timedelta(days=task.recurrence_days)
            occurrence = due.astimezone(resolve_timezone(branch.timezone)).date()
            series = task.series_id or uuid4()
            if not any(
                t.series_id == series and t.occurrence_date == occurrence and t.archived_at is None
                for t in snapshot.maintenance_tasks
            ):
                next_task = replace(
                    task,
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    status=TaskStatus.PLANNED,
                    due_at=due,
                    series_id=series,
                    occurrence_date=occurrence,
                )
                tx.maintenance_tasks.add(next_task, scope)
                MaintenanceService._copy_task_custom_values(
                    tx, snapshot, task.id, next_task.id, scope, now
                )
                self.attach_task(tx, snapshot, scope, next_task, scope.user_id, now)

    def cost_action(self, tx, snapshot, scope, record, data, payload, now):
        if data.monitoring_simulated:
            raise ValidationDomainError(
                "DEMO_EXPENSE_FORBIDDEN", "Демонстрационные работы не создают расходов."
            )
        if data.status != "accepted" or not data.task_id:
            self.invalid()
        if data.expense is not None:
            raise ConflictError("EXPENSE_ALREADY_RECORDED", "Квитанция уже учтена в расходах.")
        if payload.action == "propose_cost":
            if scope.role_code != RoleCode.ENGINEER or data.assigned_user_id != scope.user_id:
                raise ForbiddenError("FORBIDDEN", "Стоимость предлагает назначенный инженер.")
            if payload.amount_rub is None:
                raise ValidationDomainError("AMOUNT_REQUIRED", "Укажите стоимость услуги.")
            data.quote_amount_rub = format(Decimal(payload.amount_rub), ".2f")
            data.quote_status = "proposed"
            data.quote_note = payload.note
            data.quote_revision += 1
            data.quote_decision_note = ""
            data.quote_approved_by = None
            data.quote_approved_at = None
            return
        self.owner(scope)
        if payload.action in ("approve_cost", "reject_cost"):
            if data.quote_status != "proposed":
                self.invalid()
            data.quote_status = "approved" if payload.action == "approve_cost" else "rejected"
            if payload.action == "reject_cost":
                self.note_required(payload.note)
            data.quote_decision_note = payload.note
            data.quote_approved_by = scope.user_id if data.quote_status == "approved" else None
            data.quote_approved_at = now if data.quote_status == "approved" else None
            return
        if (
            data.quote_status != "approved"
            or data.quote_amount_rub is None
            or data.work_status != "completed"
        ):
            raise ConflictError(
                "EXPENSE_NOT_READY",
                "Согласуйте стоимость и примите выполненную работу перед учётом квитанции.",
            )
        if payload.paid_on is None or not payload.document_number:
            raise ValidationDomainError(
                "RECEIPT_REQUIRED", "Укажите номер и дату оплаченной квитанции."
            )
        branch = next(b for b in snapshot.branches if b.id == record.branch_id)
        if payload.paid_on > now.astimezone(resolve_timezone(branch.timezone)).date():
            raise ValidationDomainError(
                "FUTURE_PAYMENT", "Дата оплаченной квитанции не может быть в будущем."
            )
        if any(
            item.data.get("expense")
            and item.branch_id == record.branch_id
            and item.data["expense"].get("document_number") == payload.document_number
            and item.data["expense"].get("paid_on") == payload.paid_on.isoformat()
            and item.data["expense"].get("issuer_id") == str(data.assigned_user_id)
            for item in snapshot.service_requests
        ):
            raise ConflictError("DUPLICATE_RECEIPT", "Эта квитанция уже учтена по другой работе.")
        ensure_work_services_resource(tx, snapshot, scope, now)
        data.expense = ServiceReceipt(
            id=uuid4(),
            document_number=payload.document_number,
            paid_on=payload.paid_on,
            amount_rub=data.quote_amount_rub,
            confirmed_by=scope.user_id,
            issuer_id=data.assigned_user_id,
            created_at=now,
        )

    def photo(
        self, auth, item_id, content, stage, expected_version, key, now, request_id, media_dir
    ):
        from hashlib import sha256
        from io import BytesIO

        from PIL import Image, ImageOps, UnidentifiedImageError

        from app.schemas.service_requests import RequestPhoto

        if len(content) > 5 * 1024 * 1024:
            raise ValidationDomainError("PHOTO_TOO_LARGE", "Размер фотографии должен быть до 5 МБ.")
        try:
            with Image.open(BytesIO(content)) as source:
                if source.format not in ("JPEG", "PNG") or source.width * source.height > 20000000:
                    raise ValueError("unsupported image")
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((1600, 1600))
                output = BytesIO()
                image.save(output, "JPEG", quality=85)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValidationDomainError(
                "INVALID_PHOTO", "Загрузите фотографию JPEG или PNG до 20 мегапикселей."
            ) from exc
        route = f"POST /service-requests/{item_id}/photos"
        digest = sha256(stage.encode() + content).hexdigest()
        saved_path = None
        try:
            with self.uow.transaction() as tx:
                snapshot = tx.snapshot()
                scope = workflow_scope(auth, snapshot)
                record = request_record(snapshot, scope, item_id)
                data = RequestData.model_validate(thaw_value(record.data))
                allowed = (
                    scope.role_code == RoleCode.NETWORK_OWNER
                    or (data.task_id is None and record.author_id == scope.user_id)
                    or data.assigned_user_id == scope.user_id
                )
                if not allowed:
                    raise ForbiddenError(
                        "FORBIDDEN", "Фотографии добавляет автор заявки или исполнитель работы."
                    )
                replay = tx.find_or_check_idempotency(auth.user.id, route, str(key), digest)
                if replay:
                    return ServiceRequestDTO.model_validate(dict(replay.response))
                if record.version != expected_version:
                    raise StaleVersionError(
                        "STALE_VERSION", "Карточка изменилась. Обновите данные."
                    )
                if (
                    data.work_status in ("review", "completed")
                    or data.status == "rejected"
                    or len(data.photos) >= 8
                ):
                    raise ConflictError(
                        "PHOTO_NOT_ALLOWED",
                        "Загрузка недоступна или достигнут предел в 8 фотографий.",
                    )
                photo_id = uuid4()
                folder = media_dir / "work"
                folder.mkdir(parents=True, exist_ok=True)
                saved_path = folder / f"{photo_id}.jpg"
                with saved_path.open("xb") as stream:
                    stream.write(output.getvalue())
                data.photos += (RequestPhoto(id=photo_id, stage=stage),)
                data = self.event(
                    data,
                    snapshot,
                    scope,
                    record.branch_id,
                    auth.user.id,
                    "Добавлена фотография "
                    + ("до работы" if stage == "before" else "после работы"),
                    now,
                )
                candidate = replace(
                    record, updated_at=now, data=freeze_mapping(data.model_dump(mode="json"))
                )
                updated = tx.service_requests.update(
                    candidate, scope, expected_version=expected_version
                )
                result = self.commit_response(
                    tx, auth, updated, record, route, digest, key, request_id, now
                )
            return result
        except BaseException:
            if saved_path is not None:
                saved_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def event(data, snapshot, scope, branch_id, actor, text, now, recipient=None):
        network = next(b.network_id for b in snapshot.branches if b.id == branch_id)
        recipients = {
            u.id
            for u in snapshot.users
            if u.active
            and u.archived_at is None
            and u.role_code == RoleCode.NETWORK_OWNER
            and u.network_id == network
        }
        recipients.update(uid for uid in (recipient, data.assigned_user_id) if uid)
        recipients.discard(actor)
        data.events += (
            RequestEvent(
                id=uuid4(),
                at=now,
                actor_id=actor,
                actor_name=next(user.display_name for user in snapshot.users if user.id == actor),
                text=text,
                recipients=tuple(sorted(recipients, key=str)),
            ),
        )
        return data

    @staticmethod
    def owner(scope):
        if scope.role_code != RoleCode.NETWORK_OWNER:
            raise ForbiddenError("FORBIDDEN", "Решение принимает руководитель сети.")

    @staticmethod
    def note_required(value):
        if not value or not value.strip():
            raise ValidationDomainError(
                "NOTE_REQUIRED", "Заполните описание результата или причину действия."
            )

    @staticmethod
    def invalid():
        raise ConflictError("INVALID_TRANSITION", "Это действие недоступно в текущем статусе.")

    @staticmethod
    def commit_response(tx, auth, record, before, route, digest, key, request_id, now):
        dto = request_dto(record)
        serialized = dto.model_dump(mode="json")
        tx.append_audit(
            make_audit_record(
                actor_id=auth.user.id,
                action=route,
                entity_type="service_request",
                entity_id=record.id,
                before=request_dto(before).model_dump(mode="json") if before else None,
                after=serialized,
                request_id=request_id,
                now=now,
            )
        )
        tx.save_idempotency_record(
            make_idempotency_record(
                principal_id=auth.user.id,
                route=route,
                key=key,
                request_hash=digest,
                status_code=201 if before is None else 200,
                response=serialized,
                now=now,
            )
        )
        return dto
