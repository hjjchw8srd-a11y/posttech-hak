from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_app_settings, require_permission
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.common import NotFoundError
from app.domain.forecasts import Resource
from app.schemas.errors import ErrorEnvelopeDTO
from app.schemas.ml_demo import (
    ResourceForecastListDTO,
    SourceDataDTO,
    SourceHeatSummaryDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.ml_demo import MlDemoService, Page
from app.storage.json_uow import JsonUnitOfWork

ML_ERRORS = {
    status: {"model": ErrorEnvelopeDTO}
    for status in (401, 403, 404, 422, 500, 503)
}
router = APIRouter(prefix="/api/v1")
BranchReader = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ)),
]


def ml_demo(settings: Settings, auth: AuthenticatedContext) -> MlDemoService:
    if auth.snapshot.ml_dataset is None or settings.state_file is None:
        raise NotFoundError("ML_SOURCE_NOT_FOUND", "Основной набор данных не подключён.")
    return MlDemoService(JsonUnitOfWork(settings.state_file), settings.forecast_bundle_dir, auth)


@router.get(
    "/branches/{branch_id}/resource-forecasts", response_model=ResourceForecastListDTO,
    operation_id="getBranchResourceForecasts", summary="Прогнозы ресурсов отделения ML-демо",
    responses=ML_ERRORS,
)
def get_forecasts(
    branch_id: UUID,
    resource: Resource,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: BranchReader,
    period_start: Annotated[date | None, Query(alias="from")] = None,
    period_end: Annotated[date | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ResourceForecastListDTO:
    return ml_demo(settings, auth).forecasts(
        branch_id, resource, period_start, period_end, Page(limit, offset),
    )


@router.get(
    "/branches/{branch_id}/source-data", response_model=SourceDataDTO,
    operation_id="getBranchSourceData", summary="Исходные показания и тарифы отделения",
    responses=ML_ERRORS,
)
def get_source_data(
    branch_id: UUID,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: BranchReader,
) -> SourceDataDTO:
    return ml_demo(settings, auth).source_data(branch_id)


@router.get(
    "/analytics/source-heat", response_model=SourceHeatSummaryDTO,
    operation_id="getSourceHeatSummary", summary="Сводка опубликованных прогнозов",
    responses=ML_ERRORS,
)
def get_source_heat_summary(
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    resource: Resource = "heat",
) -> SourceHeatSummaryDTO:
    return ml_demo(settings, auth).heat_summary(resource, month)
