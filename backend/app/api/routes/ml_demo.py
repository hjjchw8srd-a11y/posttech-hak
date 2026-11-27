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
from app.schemas.ml_demo import MlBranchDTO, MlBranchListDTO, ResourceForecastListDTO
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
    if not settings.ml_demo_mode or settings.ml_demo_state_file is None:
        raise NotFoundError("ML_DEMO_DISABLED", "Режим ML-демо выключен.")
    return MlDemoService(JsonUnitOfWork(settings.ml_demo_state_file), settings.ml_demo_bundle_dir,
                         auth)


@router.get(
    "/ml-demo/branches", response_model=MlBranchListDTO, operation_id="listMlDemoBranches",
    summary="Доступные отделения ML-демо", responses=ML_ERRORS,
)
def list_ml_branches(
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: BranchReader,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MlBranchListDTO:
    return ml_demo(settings, auth).branches(region_id, settlement_id, Page(limit, offset))


@router.get(
    "/ml-demo/branches/{branch_id}", response_model=MlBranchDTO, operation_id="getMlDemoBranch",
    summary="Паспорт отделения ML-демо", responses=ML_ERRORS,
)
def get_ml_branch(
    branch_id: UUID,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: BranchReader,
) -> MlBranchDTO:
    return ml_demo(settings, auth).branch(branch_id)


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
