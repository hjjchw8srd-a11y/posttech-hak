from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_clock, get_uow, require_permission
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.schemas.analytics import (
    AnomalyListDTO,
    ConsumptionListDTO,
    DashboardDTO,
    RecommendationListDTO,
)
from app.services.analytics import AnalyticsService
from app.services.auth import AuthenticatedContext
from app.storage.json_uow import JsonUnitOfWork

MONTH_QUERY_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

router = APIRouter(prefix="/api/v1")


def get_analytics_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> AnalyticsService:
    return AnalyticsService(uow)


@router.get(
    "/analytics/dashboard",
    response_model=DashboardDTO,
    operation_id="analyticsDashboard",
    summary="Сводный дашборд энергопотребления",
)
def get_dashboard(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
) -> DashboardDTO:
    return service.get_dashboard(
        auth,
        month=month,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        now=clock.now(),
    )


@router.get(
    "/analytics/consumption",
    response_model=ConsumptionListDTO,
    operation_id="analyticsConsumptionList",
    summary="Детализация потребления по отделениям и ресурсам",
)
def list_consumption(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> ConsumptionListDTO:
    page = service.list_consumption(
        auth,
        month=month,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
        now=clock.now(),
    )
    return ConsumptionListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/analytics/anomalies",
    response_model=AnomalyListDTO,
    operation_id="analyticsAnomalyList",
    summary="Список выявленных аномалий превышения",
)
def list_anomalies(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> AnomalyListDTO:
    page = service.list_anomalies(
        auth,
        month=month,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
        now=clock.now(),
    )
    return AnomalyListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/analytics/recommendations",
    response_model=RecommendationListDTO,
    operation_id="analyticsRecommendationList",
    summary="Рекомендации по снижению перерасхода",
)
def list_recommendations(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[AnalyticsService, Depends(get_analytics_service)],
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> RecommendationListDTO:
    page = service.list_recommendations(
        auth,
        month=month,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
        now=clock.now(),
    )
    return RecommendationListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )
