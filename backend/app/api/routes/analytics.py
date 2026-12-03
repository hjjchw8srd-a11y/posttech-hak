from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_clock, get_uow, require_permission
from app.domain.access import PermissionAction
from app.domain.calculations import build_consumption_report
from app.domain.clock import Clock
from app.domain.common import AnalyticKind, NotFoundError, ValidationDomainError
from app.schemas.analytics import (
    AnomalyListDTO,
    BenefitListDTO,
    BenefitPeriodDTO,
    ConsumptionListDTO,
    DashboardDTO,
    RecommendationListDTO,
)
from app.schemas.dataset import DatasetBranchDTO, DatasetResourceDTO
from app.services.analytics import AnalyticsService
from app.services.auth import AuthenticatedContext
from app.services.benefit import actual_branch_benefits, latest_benefit_period
from app.services.demo_benefit import demo_benefit
from app.storage.json_uow import JsonUnitOfWork

MONTH_QUERY_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

router = APIRouter(prefix="/api/v1")


def get_analytics_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> AnalyticsService:
    return AnalyticsService(uow)


@router.get(
    "/analytics/dataset-months",
    response_model=list[str],
    operation_id="getDatasetMonths",
    summary="Доступные месяцы поставки для аналитики",
)
def get_dataset_months(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
) -> list[str]:
    base = uow.dataset_base
    if base is None:
        return []
    branch = min(
        (
            branch for branch in auth.snapshot.branches
            if branch.archived_at is None and auth.scope.allows_branch_id(branch.id)
            and (branch.dataset_code or branch.id == auth.scope.primary_branch_id)
        ),
        key=lambda branch: (branch.postal_code, str(branch.id)),
        default=None,
    )
    view = base.branch_view(branch.id) if branch is not None else None
    return sorted(view["months"]) if view else []


@router.get(
    "/branches/{branch_id}/dataset",
    response_model=DatasetBranchDTO | None,
    operation_id="getBranchDataset",
    summary="Паспорт поставки и месячные факты и прогнозы ОПС",
)
def get_branch_dataset(
    branch_id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
    month: Annotated[str | None, Query(pattern=MONTH_QUERY_PATTERN)] = None,
) -> DatasetBranchDTO | None:
    if not auth.scope.allows_branch_id(branch_id) or not any(
        branch.id == branch_id and branch.archived_at is None for branch in auth.snapshot.branches
    ):
        raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")
    base = uow.dataset_base
    view = base.branch_view(branch_id) if base else None
    if view is None:
        return None
    months = sorted(view["months"])
    current_month = clock.now().strftime("%Y-%m")
    if month is None:
        month = next((value for value in reversed(months) if value < current_month), current_month)
    stored = view["months"].get(month, {})
    date = f"{month}-01"
    passport = view["passport"] | next(
        (
            row
            for row in view.get("passport_history", ())
            if row["effective_from"] <= date < row["effective_to"]
        ),
        {},
    )
    report = build_consumption_report(auth.snapshot, auth.scope, month=month, branch_id=branch_id)
    items = []
    for row in report.rows:
        resource = row.analytic_kind.value
        data = stored.get(resource, {})
        items.append(
            DatasetResourceDTO(
                resource=resource,
                unit=row.unit.value,
                actual=str(row.quantity) if row.quantity is not None else None,
                cost_rub=str(row.cost_rub) if row.cost_rub is not None else None,
                forecast=data.get("forecast"),
                forecast_source=data.get("forecast_source"),
            )
        )
    if "personnel" in stored:
        items.append(
            DatasetResourceDTO(
                resource="personnel",
                **{
                    key: stored["personnel"].get(key)
                    for key in ("unit", "actual", "cost_rub", "forecast", "forecast_source")
                },
            )
        )
    return DatasetBranchDTO(
        branch_code=view["branch_code"],
        dataset_version="2.1",
        months=months,
        passport=passport,
        items=items,
    )


@router.get(
    "/analytics/benefit-period", response_model=BenefitPeriodDTO, operation_id="getBenefitPeriod"
)
def get_benefit_period(
    branch_id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
    clock: Annotated[Clock, Depends(get_clock)],
) -> BenefitPeriodDTO:
    return latest_benefit_period(auth, branch_id, clock.now())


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
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    branch_id: UUID | None = None,
    demo_branch: Annotated[str | None, Query(pattern=r"^OPS-[0-9]{4}$")] = None,
    resource: Literal["heat", "electricity", "water", "gas"] = "heat",
    mode: Literal["actual", "forecast"] = "actual",
    fraction_pct: Annotated[int, Query(ge=0, le=100)] = 100,
) -> BenefitListDTO:
    if demo_branch is not None and not auth.snapshot.is_demo:
        raise NotFoundError("NOT_FOUND", "Демонстрационный набор недоступен в рабочем режиме.")
    filter_resource = demo_branch is not None
    if (branch_id is None) == (demo_branch is None):
        raise ValidationDomainError("INVALID_BENEFIT_BRANCH", "Укажите одно отделение.")
    base = uow.dataset_base
    if base is not None:
        allowed = {
            code: uid for uid, code in base.branch_codes.items() if auth.scope.allows_branch_id(uid)
        }
        if demo_branch is not None:
            branch_id = allowed.get(demo_branch)
            if branch_id is None:
                raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")
        if mode == "forecast":
            code = base.branch_codes.get(branch_id)
            if code not in allowed:
                raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")
            if branch_id in base.collections.get("branches", {}):
                raise ValidationDomainError(
                    "FORECAST_INPUTS_UNAVAILABLE",
                    "Для дополнительных синтетических ОПС нет сохранённого прогноза.",
                )
            if not "2023-01" <= month <= "2025-12":
                raise ValidationDomainError("INVALID_DEMO_PERIOD", "Месяц вне данных 2023–2025.")
            return BenefitListDTO(
                items=[
                    demo_benefit(
                        code,
                        AnalyticKind(resource),
                        month,
                        mode,
                        fraction_pct,
                        dataset_21=True,
                        allowed_codes=set(allowed),
                    )
                ]
            )
        demo_branch = None
    if demo_branch is not None:
        if not "2023-01" <= month <= "2025-12":
            raise ValidationDomainError("INVALID_DEMO_PERIOD", "Месяц вне демоданных 2023–2025.")
        return BenefitListDTO(
            items=[
                demo_benefit(demo_branch, AnalyticKind(resource), month, mode, fraction_pct),
            ]
        )
    if branch_id is not None and mode == "actual":
        now = clock.now()
        AnalyticsService._validate_not_future_month(month, now)
        return BenefitListDTO(
            items=[
                item
                for item in actual_branch_benefits(auth, branch_id, month, fraction_pct, now)
                if not filter_resource or item.resource == resource
            ]
        )
    raise ValidationDomainError(
        "FORECAST_INPUTS_UNAVAILABLE",
        "Прогноз пока доступен для синтетической сети v2.",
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
