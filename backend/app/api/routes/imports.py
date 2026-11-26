from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Request, Response, UploadFile

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.routes.catalogs import require_if_match
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.schemas.imports import (
    EmptyDTO,
    ImportPreviewDTO,
    ImportResultDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.imports import MAX_IMPORT_BYTES, ImportsService
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_imports_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
) -> ImportsService:
    return ImportsService(uow)


@router.post(
    "/imports/readings/preview",
    response_model=ImportPreviewDTO,
    status_code=201,
    operation_id="previewReadingsImport",
    summary="Предпросмотр импорта показаний",
)
def preview_readings_import(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File(...)],
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.IMPORT_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ImportsService, Depends(get_imports_service)],
) -> ImportPreviewDTO:
    raw_bytes = file.file.read(MAX_IMPORT_BYTES + 1)
    outcome = service.preview_readings(
        auth,
        filename=file.filename,
        content_type=file.content_type,
        raw_bytes=raw_bytes,
        idempotency_key=idempotency_key,
        route="POST /imports/readings/preview",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.post(
    "/imports/{id}/commit",
    response_model=ImportResultDTO,
    status_code=200,
    operation_id="commitReadingsImport",
    summary="Подтверждение импорта показаний",
)
def commit_readings_import(
    id: UUID,
    payload: EmptyDTO,
    request: Request,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.IMPORT_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ImportsService, Depends(get_imports_service)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> ImportResultDTO:
    _ = payload
    expected_version = require_if_match(if_match)
    return service.commit_import(
        auth,
        id,
        expected_version=expected_version,
        idempotency_key=idempotency_key,
        route=f"POST /imports/{id}/commit",
        request_id=request.state.request_id,
        now=clock.now(),
    )
