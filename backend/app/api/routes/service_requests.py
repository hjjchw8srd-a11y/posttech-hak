from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, UploadFile, File
from fastapi.responses import FileResponse

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_app_settings,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.routes.catalogs import require_if_match
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.schemas.service_requests import (
    RequestAssigneeDTO,
    RequestCommandDTO,
    RequestCreateDTO,
    ServiceRequestDTO,
    ServiceRequestListDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.service_requests import ServiceRequestsService, eligible_engineers, workflow_scope
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1/service-requests", tags=["Заявки и работы"])
ReadAuth = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.REQUEST_READ))
]
WriteAuth = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.REQUEST_WRITE))
]
Uow = Annotated[JsonUnitOfWork, Depends(get_uow)]
ClockDep = Annotated[Clock, Depends(get_clock)]
WriteLimit = Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
Version = Annotated[str | None, Header(alias="If-Match")]


@router.get("", response_model=ServiceRequestListDTO, operation_id="listServiceRequests")
def list_requests(
    auth: ReadAuth,
    uow: Uow,
    branch_id: UUID | None = None,
    q: str = Query(default="", max_length=200),
    work_only: bool = False,
    unread_only: bool = False,
    equipment_id: UUID | None = None,
    view: Literal["all", "pending", "accepted", "closed", "active", "completed"] = "all",
    month: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    return ServiceRequestsService(uow).list(
        auth, branch_id, q, work_only, limit, offset, view, month, unread_only, equipment_id
    )


@router.get(
    "/assignees", response_model=list[RequestAssigneeDTO], operation_id="serviceRequestAssignees"
)
def assignees(auth: ReadAuth):
    scope = workflow_scope(auth, auth.snapshot)
    return eligible_engineers(auth.snapshot, scope)


@router.post(
    "", response_model=ServiceRequestDTO, status_code=201, operation_id="createServiceRequest"
)
def create(
    payload: RequestCreateDTO,
    request: Request,
    response: Response,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
):
    dto = ServiceRequestsService(uow).create(
        auth, payload, key, clock.now(), request.state.request_id
    )
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.get("/{id}", response_model=ServiceRequestDTO, operation_id="getServiceRequest")
def detail(id: UUID, auth: ReadAuth, uow: Uow, response: Response):
    dto = ServiceRequestsService(uow).get(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.post("/{id}/actions", response_model=ServiceRequestDTO, operation_id="serviceRequestAction")
def action(
    id: UUID,
    payload: RequestCommandDTO,
    request: Request,
    response: Response,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
    version: Version = None,
):
    dto = ServiceRequestsService(uow).command(
        auth, id, payload, require_if_match(version), key, clock.now(), request.state.request_id
    )
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.post("/{id}/photos", response_model=ServiceRequestDTO, operation_id="uploadWorkPhoto")
async def upload_photo(
    id: UUID,
    request: Request,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
    settings: Annotated[Settings, Depends(get_app_settings)],
    file: Annotated[UploadFile, File()],
    stage: Literal["before", "after"] = "before",
    version: Version = None,
):
    service = ServiceRequestsService(uow)
    service.get(auth, id)
    content = await file.read(5 * 1024 * 1024 + 1)
    return service.photo(
        auth,
        id,
        content,
        stage,
        require_if_match(version),
        key,
        clock.now(),
        request.state.request_id,
        settings.media_dir,
    )


@router.get(
    "/{id}/photos/{photo_id}",
    operation_id="getWorkPhoto",
    response_class=FileResponse,
    responses={
        200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def photo(
    id: UUID,
    photo_id: UUID,
    auth: ReadAuth,
    uow: Uow,
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    from app.domain.common import NotFoundError

    dto = ServiceRequestsService(uow).get(auth, id)
    path = settings.media_dir / "work" / f"{photo_id}.jpg"
    if not any(p.id == photo_id for p in dto.data.photos) or not path.is_file():
        raise NotFoundError("NOT_FOUND", "Фотография недоступна.")
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
    )
