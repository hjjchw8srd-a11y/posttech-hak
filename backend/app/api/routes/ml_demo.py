from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app.api.dependencies import get_app_settings, require_permission
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.common import NotFoundError
from app.domain.forecasts import Resource
from app.domain.reporting import ReportColumn, ReportTable
from app.schemas.errors import ErrorEnvelopeDTO
from app.schemas.ml_demo import (
    ResourceForecastListDTO,
    SourceDataDTO,
    SourceHeatSummaryDTO,
)
from app.schemas.source_analytics import SourceAnalyticsDTO, SourceAnalyticsQuery, SourceExportQuery
from app.services.auth import AuthenticatedContext
from app.services.exports import _render_csv, _render_xlsx
from app.services.ml_demo import MlDemoService, Page, month_period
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


@router.get(
    "/analytics/source-resource", response_model=SourceAnalyticsDTO,
    operation_id="getSourceResourceAnalytics", summary="Фактическое потребление и прогнозы",
    responses=ML_ERRORS,
)
def get_source_resource_analytics(
    query: Annotated[SourceAnalyticsQuery, Query()],
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ))
    ],
) -> SourceAnalyticsDTO:
    return ml_demo(settings, auth).resource_analytics(query)


@router.get(
    "/analytics/source-resource/export", response_class=Response,
    operation_id="exportSourceResourceAnalytics", summary="Выгрузка исходной аналитики",
    responses={
        200: {"content": {
            "text/csv": {"schema": {"type": "string"}},
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                "schema": {"type": "string", "format": "binary"},
            },
        }},
        **ML_ERRORS,
    },
)
def export_source_resource_analytics(
    query: Annotated[SourceExportQuery, Query()],
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EXPORT_READ))
    ],
) -> Response:
    service = ml_demo(settings, auth)
    columns, rows, month = source_report(service, query)
    if not rows:
        raise NotFoundError(
            "SOURCE_REPORT_UNAVAILABLE", "За выбранный период нет строк для отчёта.",
        )
    table = ReportTable(columns, rows, auth.snapshot.revision, {})
    if query.format == "xlsx":
        content = _render_xlsx(table, "Данные архива")
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = _render_csv(table)
        media = "text/csv"
    suffix = f"-{month}" if month is not None else ""
    filename = f"source-{query.dataset}{suffix}.{query.format}"
    return Response(
        content, media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def source_report(
    service: MlDemoService, query: SourceExportQuery,
) -> tuple[list[ReportColumn], list[dict[str, object]], str | None]:
    if query.branch_id is not None:
        service.branch(query.branch_id)
    unlimited = Page(2**31 - 1, 0)
    if query.dataset == "branches":
        columns = [
            ReportColumn("source_id", "ОПС", "text"),
            ReportColumn("region_name", "Регион", "text"),
            ReportColumn("settlement_name", "Населённый пункт", "text"),
            ReportColumn("address", "Адрес", "text"),
            ReportColumn("postal_code", "Индекс", "text"),
            ReportColumn("timezone", "Часовой пояс", "text"),
            ReportColumn("area_m2", "Площадь, м²", "decimal"),
            ReportColumn("heated_area_m2", "Отапливаемая площадь, м²", "decimal"),
        ]
        branches = service.branches(
            query.region_id, query.settlement_id, unlimited, branch_id=query.branch_id, q=query.q,
        )
        return columns, [
            {col.key: getattr(row, col.key) for col in columns} for row in branches.items
        ], None
    if query.dataset in {"readings", "peers"}:
        month = query.month or service.resource_analytics(SourceAnalyticsQuery(limit=1)).month
        month_period(month)
        if query.dataset == "readings":
            columns = [
                ReportColumn("branch", "ОПС", "text"),
                ReportColumn("meter", "Прибор", "text"),
                ReportColumn("recorded_on", "Дата", "text"),
                ReportColumn("value", "Показание, Гкал", "decimal"),
                ReportColumn("status", "Статус показания", "text"),
            ]
            branches = service.branches(
                query.region_id, query.settlement_id, unlimited,
                branch_id=query.branch_id, q=query.q,
            )
            rows = (
                service.source_report_readings(branches.items, month)
                if query.resource == "heat" else []
            )
            return columns, [dict(row) for row in rows], month
        rank = service.peers(query.resource, month, unlimited, query.region_id, query.settlement_id)
        columns = [
            ReportColumn("rank", "Место", "integer"),
            ReportColumn("source_branch_id", "ОПС", "text"),
            ReportColumn("settlement_name", "Населённый пункт", "text"),
            ReportColumn("score", "К уровню аналогов, %", "decimal"),
        ]
        return columns, [
            {col.key: getattr(row, col.key) for col in columns}
            for row in rank.items if query.branch_id is None or row.branch_id == query.branch_id
        ], month

    result = service.resource_analytics(query.model_copy(
        update={"limit": unlimited.limit, "offset": 0},
    ))
    columns = [
        ReportColumn("source_branch_id", "ОПС", "text"),
        ReportColumn("settlement", "Населённый пункт", "text"),
        ReportColumn("actual", "Факт, Гкал", "decimal"),
        ReportColumn("cost", "Стоимость тепла, ₽", "decimal"),
        ReportColumn("period_start", "Начало интервала", "text"),
        ReportColumn("period_end", "Конец интервала", "text"),
        ReportColumn("forecast", "Прогноз, Гкал", "decimal"),
        ReportColumn("upper_bound", "Верхняя граница, Гкал", "decimal"),
        ReportColumn("excess_cost", "Стоимость превышения, ₽", "decimal"),
        ReportColumn("anomaly_status", "Статус аномалии", "text"),
        ReportColumn("recommendation", "Рекомендация", "text"),
    ]
    return columns, [
        {col.key: getattr(row, col.key) for col in columns} for row in result.items
    ], result.month
