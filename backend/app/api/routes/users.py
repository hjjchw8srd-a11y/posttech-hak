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
from app.schemas.auth import UserDTO
from app.schemas.users import (
    AuditListDTO,
    RoleListDTO,
    UserCreateDTO,
    UserCredentialsDTO,
    UserListDTO,
    UserPatchDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.users import UsersService
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_users_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> UsersService:
    return UsersService(uow)


@router.get(
    "/users",
    response_model=UserListDTO,
    operation_id="listUser",
    summary="Список пользователей системы",
)
def list_users(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_READ))
    ],
    service: Annotated[UsersService, Depends(get_users_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> UserListDTO:
    page = service.list_users(auth, q=q, sort=sort, limit=limit, offset=offset)
    return UserListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/users",
    response_model=UserDTO,
    status_code=201,
    operation_id="createUser",
    summary="Создать пользователя",
)
def create_user(
    payload: UserCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[UsersService, Depends(get_users_service)],
) -> UserDTO:
    outcome = service.create_user(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /users",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.put(
    "/users/{id}/credentials", response_model=UserDTO, operation_id="resetUserCredentials",
    summary="Выдать временный пароль сотруднику или инженеру",
)
def reset_user_credentials(
    id: UUID,
    payload: UserCredentialsDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[UsersService, Depends(get_users_service)],
) -> UserDTO:
    dto = service.reset_credentials(
        auth, id, payload, expected_version=expected_version,
        request_id=request.state.request_id, now=clock.now(),
    )
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.get(
    "/users/{id}",
    response_model=UserDTO,
    operation_id="getUser",
    summary="Получить пользователя",
)
def get_user(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_READ))
    ],
    service: Annotated[UsersService, Depends(get_users_service)],
) -> UserDTO:
    dto = service.get_user(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/users/{id}",
    response_model=UserDTO,
    operation_id="updateUser",
    summary="Обновить пользователя и область доступа",
)
def update_user(
    id: UUID,
    payload: UserPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[UsersService, Depends(get_users_service)],
) -> UserDTO:
    outcome = service.update_user(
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
    "/users/{id}",
    status_code=204,
    operation_id="archiveUser",
    summary="Архивировать пользователя",
)
def archive_user(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ADMIN_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[UsersService, Depends(get_users_service)],
) -> Response:
    service.archive_user(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/roles",
    response_model=RoleListDTO,
    operation_id="listRole",
    summary="Список фиксированных ролей безопасности",
)
def list_roles(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.USER_ME_READ))
    ],
    service: Annotated[UsersService, Depends(get_users_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> RoleListDTO:
    page = service.list_roles(auth, q=q, sort=sort, limit=limit, offset=offset)
    return RoleListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/audit",
    response_model=AuditListDTO,
    operation_id="listAudit",
    summary="Журнал аудита действий",
)
def list_audit(
    auth: Annotated[AuthenticatedContext, Depends(require_permission(PermissionAction.AUDIT_READ))],
    service: Annotated[UsersService, Depends(get_users_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    actor_id: Annotated[UUID | None, Query()] = None,
    entity_id: Annotated[UUID | None, Query()] = None,
) -> AuditListDTO:
    page = service.list_audit(
        auth,
        actor_id=actor_id,
        entity_id=entity_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return AuditListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )
