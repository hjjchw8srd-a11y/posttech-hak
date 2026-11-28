from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import get_uow, require_permission
from app.domain.access import PermissionAction
from app.domain.common import TaskStatus, ValidationDomainError
from app.domain.reporting import ReportingService
from app.schemas.resources import MonthStr
from app.services.auth import AuthenticatedContext
from app.services.exports import (
    ExportDataset,
    ExportFormat,
    ExportsService,
    LeaderboardDirection,
    LeaderboardLevel,
    LeaderboardMetric,
)
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_reporting_service(request: Request) -> ReportingService | None:
    return getattr(request.app.state, "reporting_service", None)


def get_exports_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    reporting_service: Annotated[ReportingService | None, Depends(get_reporting_service)],
) -> ExportsService:
    return ExportsService(uow, reporting_service)


@router.get(
    "/exports/{dataset}",
    operation_id="exportDataset",
    summary="Экспорт данных в CSV или XLSX",
    responses={
        200: {
            "content": {
                "text/csv": {"schema": {"type": "string", "format": "binary"}},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                },
            },
            "description": "Экспорт scoped dataset",
        }
    },
)
def export_dataset(
    dataset: ExportDataset,
    request: Request,
    fmt: Annotated[ExportFormat, Query(alias="format")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EXPORT_READ))
    ],
    service: Annotated[ExportsService, Depends(get_exports_service)],
    month: Annotated[MonthStr | None, Query()] = None,
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    level: Annotated[LeaderboardLevel | None, Query()] = None,
    metric: Annotated[LeaderboardMetric | None, Query()] = None,
    cohort_branch_id: Annotated[UUID | None, Query()] = None,
    direction: Annotated[LeaderboardDirection | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    meter_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[TaskStatus | None, Query()] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
) -> Response:
    if "limit" in request.query_params or "offset" in request.query_params:
        raise ValidationDomainError(
            "PAGINATION_NOT_ALLOWED",
            "Параметры limit и offset запрещены при экспорте.",
        )

    payload = service.export_dataset(
        auth,
        dataset=dataset,
        fmt=fmt,
        month=month,
        resource_id=resource_id,
        level=level,
        metric=metric,
        cohort_branch_id=cohort_branch_id,
        direction=direction,
        q=q,
        sort=sort,
        meter_id=meter_id,
        status=status,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
    )
    return Response(
        content=payload.content,
        media_type=payload.media_type,
        headers={
            "Content-Disposition": payload.content_disposition,
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
