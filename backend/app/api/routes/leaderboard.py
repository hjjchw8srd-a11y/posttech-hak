from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_app_settings, get_clock, get_uow, require_permission
from app.api.routes.ml_demo import ML_ERRORS, ml_demo
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.domain.forecasts import Resource
from app.schemas.leaderboard import (
    LeaderboardDirection,
    LeaderboardDTO,
    LeaderboardLevel,
    LeaderboardMetric,
    MethodologyDTO,
)
from app.schemas.ml_demo import MlLeaderboardDTO
from app.services.auth import AuthenticatedContext
from app.services.leaderboard import LeaderboardService
from app.services.ml_demo import Page
from app.storage.json_uow import JsonUnitOfWork

MONTH_QUERY_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

router = APIRouter(prefix="/api/v1")


def get_leaderboard_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
) -> LeaderboardService:
    return LeaderboardService(uow)


@router.get(
    "/leaderboard",
    response_model=LeaderboardDTO,
    operation_id="getLeaderboard",
    summary="Рейтинг отделений в сопоставимой группе",
)
def get_leaderboard(
    level: Annotated[LeaderboardLevel, Query()],
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    resource_id: Annotated[str, Query(max_length=2000)],
    metric: Annotated[LeaderboardMetric, Query()],
    cohort_branch_id: Annotated[UUID, Query()],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.LEADERBOARD_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[LeaderboardService, Depends(get_leaderboard_service)],
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    direction: Annotated[LeaderboardDirection, Query()] = "leaders",
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LeaderboardDTO:
    return service.get_leaderboard(
        auth,
        level=level,
        month=month,
        resource_id=resource_id,
        metric=metric,
        cohort_branch_id=cohort_branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        direction=direction,
        q=q,
        limit=limit,
        offset=offset,
        now=clock.now(),
    )


@router.get(
    "/leaderboard/methodology",
    response_model=MethodologyDTO,
    operation_id="leaderboardMethodology",
    summary="Методология расчёта рейтингов и порогов сопоставимости",
)
def get_methodology(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.LEADERBOARD_READ))
    ],
    service: Annotated[LeaderboardService, Depends(get_leaderboard_service)],
) -> MethodologyDTO:
    return service.get_methodology(auth)


@router.get(
    "/leaderboard/ml", response_model=MlLeaderboardDTO, operation_id="getMlLeaderboard",
    summary="Рейтинг по стоимости превышения теплового прогноза", responses=ML_ERRORS,
)
def get_ml_leaderboard(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.LEADERBOARD_READ))
    ],
    metric: Literal["ml_excess_cost"] = "ml_excess_cost",
    resource: Resource = "heat",
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MlLeaderboardDTO:
    return ml_demo(settings, auth).leaderboard(
        resource, month, region_id, settlement_id, Page(limit, offset),
    )
