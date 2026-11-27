from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.routes.catalogs import require_if_match
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.domain.common import TaskStatus
from app.schemas.branches import TaskDTO
from app.schemas.imports import EmptyDTO
from app.schemas.maintenance import (
    CompleteTaskDTO,
    MaintenanceLogListDTO,
    NotificationDTO,
    NotificationListDTO,
    TaskCreateDTO,
    TaskListDTO,
    TaskPatchDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.maintenance import MaintenanceService
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_maintenance_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
) -> MaintenanceService:
    return MaintenanceService(uow)


@router.get(
    "/tasks",
    response_model=TaskListDTO,
    operation_id="listTask",
    summary="Список работ",
)
def list_tasks(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_READ))
    ],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[TaskStatus | None, Query()] = None,
    from_at: Annotated[datetime | None, Query(alias="from")] = None,
    to_at: Annotated[datetime | None, Query(alias="to")] = None,
    assigned_user_id: Annotated[UUID | None, Query()] = None,
    contractor_id: Annotated[UUID | None, Query()] = None,
) -> TaskListDTO:
    page = service.list_tasks(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        status=status,
        from_at=from_at,
        to_at=to_at,
        assigned_user_id=assigned_user_id,
        contractor_id=contractor_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return TaskListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/tasks",
    response_model=TaskDTO,
    status_code=201,
    operation_id="createTask",
    summary="Создать работу",
)
def create_task(
    payload: TaskCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> TaskDTO:
    outcome = service.create_task(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /tasks",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/tasks/{id}",
    response_model=TaskDTO,
    operation_id="getTask",
    summary="Получить работу",
)
def get_task(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_READ))
    ],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> TaskDTO:
    dto = service.get_task(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/tasks/{id}",
    response_model=TaskDTO,
    operation_id="updateTask",
    summary="Обновить работу",
)
def update_task(
    id: UUID,
    payload: TaskPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> TaskDTO:
    outcome = service.update_task(
        auth,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.delete(
    "/tasks/{id}",
    status_code=204,
    operation_id="archiveTask",
    summary="Архивировать работу",
)
def archive_task(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> Response:
    service.archive_task(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.post(
    "/tasks/{id}/complete",
    response_model=TaskDTO,
    operation_id="completeTask",
    summary="Завершить работу",
)
def complete_task(
    id: UUID,
    payload: CompleteTaskDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_COMPLETE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> TaskDTO:
    outcome = service.complete_task(
        auth,
        id,
        payload,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
        route=f"POST /tasks/{id}/complete",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/tasks/{id}/logs",
    response_model=MaintenanceLogListDTO,
    operation_id="listTaskLogs",
    summary="Журнал выполнения работы",
)
def list_task_logs(
    id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.LOG_READ))
    ],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> MaintenanceLogListDTO:
    page = service.list_task_logs(
        auth,
        id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return MaintenanceLogListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/notifications",
    response_model=NotificationListDTO,
    operation_id="listNotifications",
    summary="Список уведомлений текущего пользователя",
)
def list_notifications(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.NOTIFICATION_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> NotificationListDTO:
    page = service.list_notifications(
        auth,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
        now=clock.now(),
    )
    return NotificationListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/notifications/{id}/read",
    response_model=NotificationDTO,
    operation_id="readNotification",
    summary="Отметить уведомление прочитанным",
)
def read_notification(
    id: UUID,
    payload: EmptyDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext,
        Depends(require_permission(PermissionAction.NOTIFICATION_MARK_READ)),
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[MaintenanceService, Depends(get_maintenance_service)],
) -> NotificationDTO:
    _ = payload
    outcome = service.mark_notification_read(
        auth,
        id,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
        route=f"POST /notifications/{id}/read",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto
