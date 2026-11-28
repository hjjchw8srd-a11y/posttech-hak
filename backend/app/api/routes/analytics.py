from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_clock, get_uow, require_permission
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.domain.common import AnalyticKind, ValidationDomainError
from app.schemas.analytics import (
    AnomalyListDTO,
    BenefitListDTO,
    ConsumptionListDTO,
    DashboardDTO,
    RecommendationListDTO,
)
from app.services.analytics import AnalyticsService
from app.services.auth import AuthenticatedContext
from app.services.benefit import actual_branch_benefits
from app.services.demo_benefit import demo_benefit
from app.storage.json_uow import JsonUnitOfWork

MONTH_QUERY_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

router = APIRouter(prefix="/api/v1")


def get_analytics_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> AnalyticsService:
    return AnalyticsService(uow)


@router.get(
    "/analytics/benefit",
    response_model=BenefitListDTO,
    operation_id="analyticsBenefit",
    summary="Перерасход и сценарная экономия относительно сопоставимого ОПС",
)
def get_benefit(
    month: Annotated[str, Query(pattern=MONTH_QUERY_PATTERN)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
    branch_id: UUID | None = None,
    demo_branch: Annotated[str | None, Query(pattern=r"^OPS-[0-9]{4}$")] = None,
    resource: Literal["heat", "electricity", "water", "gas"] = "heat",
    mode: Literal["actual", "forecast"] = "actual",
    fraction_pct: Annotated[int, Query(ge=0, le=100)] = 100,
) -> BenefitListDTO:
    if (branch_id is None) == (demo_branch is None):
        raise ValidationDomainError("INVALID_BENEFIT_BRANCH", "Укажите одно отделение.")
    if demo_branch is not None:
        if not "2023-01" <= month <= "2025-12":
            raise ValidationDomainError("INVALID_DEMO_PERIOD", "Месяц вне демоданных 2023–2025.")
        return BenefitListDTO(items=[
            demo_benefit(demo_branch, AnalyticKind(resource), month, mode, fraction_pct),
        ])
    if branch_id is not None and mode == "actual":
        now = clock.now()
        AnalyticsService._validate_not_future_month(month, now)
        return BenefitListDTO(
            items=actual_branch_benefits(auth, branch_id, month, fraction_pct, now)
        )
    raise ValidationDomainError(
        "FORECAST_INPUTS_UNAVAILABLE", "Прогноз пока доступен для синтетической сети v2.",
    )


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
