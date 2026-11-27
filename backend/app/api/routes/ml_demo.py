from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.dependencies import enforce_write_rate_limit, get_app_settings, require_permission
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.common import NotFoundError
from app.domain.forecasts import Resource
from app.domain.reporting import ReportColumn, ReportTable
from app.schemas.errors import ErrorEnvelopeDTO
from app.schemas.heat_operations import (
    HeatBranchOperationsDTO,
    HeatNetworkMoneyDTO,
    HeatPaymentDTO,
    HeatQualityCaseDTO,
    HeatWorkCompleteDTO,
    HeatWorkCreateDTO,
    HeatWorkDTO,
)
from app.schemas.ml_demo import (
    ResourceForecastListDTO,
    SourceDataDTO,
    SourceHeatSummaryDTO,
    SourcePeerDTO,
    SourceReadingSavedDTO,
    SourceReadingWriteDTO,
)
from app.schemas.source_analytics import (
    MONTH_PATTERN,
    SourceAnalyticsDTO,
    SourceAnalyticsQuery,
    SourceExportQuery,
)
from app.services.auth import AuthenticatedContext
from app.services.exports import _render_csv, _render_xlsx
from app.services.ml_demo import MlDemoService, Page, month_period
from app.services.source_heat_operations import SourceHeatOperations
from app.storage.json_uow import JsonUnitOfWork

ML_ERRORS = {
    status: {"model": ErrorEnvelopeDTO}
    for status in (401, 403, 404, 422, 500, 503)
}
ML_WRITE_ERRORS = ML_ERRORS | {
    status: {"model": ErrorEnvelopeDTO} for status in (409, 412, 429)
}
router = APIRouter(prefix="/api/v1")
BranchReader = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ)),
]
TaskReader = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_READ)),
]
TaskWriter = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_WRITE)),
]
TaskCompleter = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.TASK_COMPLETE)),
]
AnalyticsReader = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.ANALYTICS_READ)),
]
ReadingWriter = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.READING_WRITE)),
]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
HeatMonth = Annotated[str, Path(pattern=MONTH_PATTERN)]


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
    "/branches/{branch_id}/source-peers", response_model=SourcePeerDTO | None,
    operation_id="getSourceBranchPeers", summary="Сопоставимые отделения за закрытый месяц",
    responses=ML_ERRORS,
)
def get_source_branch_peers(
    branch_id: UUID, month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
    settings: Annotated[Settings, Depends(get_app_settings)], auth: BranchReader,
) -> SourcePeerDTO | None:
    return ml_demo(settings, auth).branch_peers(branch_id, month)


@router.put(
    "/branches/{branch_id}/source-data/readings/{reading_id}", response_model=SourceReadingSavedDTO,
    operation_id="saveSourceReading", summary="Записать или исправить архивное показание",
    dependencies=[Depends(enforce_write_rate_limit)], responses=ML_WRITE_ERRORS,
)
def save_source_reading(
    branch_id: UUID, reading_id: UUID, body: SourceReadingWriteDTO, request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth: ReadingWriter,
) -> SourceReadingSavedDTO:
    version = ml_demo(settings, auth).save_source_reading(
        branch_id, reading_id, body, request.state.request_id,
    )
    return SourceReadingSavedDTO(version=version)


@router.get(
    "/branches/{branch_id}/heat-operations/{month}", response_model=HeatBranchOperationsDTO | None,
    operation_id="getHeatBranchOperations", summary="Договор и действия отделения",
    responses=ML_ERRORS,
)
def get_heat_branch_operations(
    branch_id: UUID, month: HeatMonth, settings: AppSettings, auth: BranchReader,
):
    demo = ml_demo(settings, auth)
    demo._require_branch(branch_id)
    return SourceHeatOperations(demo).detail(branch_id, month) if demo.has_operations else None


@router.put(
    "/branches/{branch_id}/heat-operations/{month}/tasks", response_model=HeatWorkDTO,
    operation_id="createHeatBranchTask", summary="Назначить инженеру проверку отопления",
    dependencies=[Depends(enforce_write_rate_limit)], responses=ML_WRITE_ERRORS,
)
def create_heat_branch_task(
    branch_id: UUID, month: HeatMonth, body: HeatWorkCreateDTO, request: Request,
    settings: AppSettings, auth: TaskWriter,
):
    operations = SourceHeatOperations(ml_demo(settings, auth))
    return operations.add_task(branch_id, month, body, request.state.request_id)


@router.get(
    "/maintenance/source-heat", response_model=list[HeatWorkDTO] | None,
    operation_id="listHeatWork", summary="Журнал проверок отопления", responses=ML_ERRORS,
)
def get_heat_work(settings: AppSettings, auth: TaskReader):
    demo = ml_demo(settings, auth)
    return SourceHeatOperations(demo).tasks() if demo.has_operations else None


@router.put(
    "/maintenance/source-heat/{task_id}/complete", response_model=HeatWorkDTO,
    operation_id="completeHeatWork", summary="Сохранить результат проверки отопления",
    dependencies=[Depends(enforce_write_rate_limit)], responses=ML_WRITE_ERRORS,
)
def complete_heat_work(
    task_id: UUID, body: HeatWorkCompleteDTO, request: Request,
    settings: AppSettings, auth: TaskCompleter,
):
    operations = SourceHeatOperations(ml_demo(settings, auth))
    return operations.complete_task(task_id, body.result, request.state.request_id)


@router.put(
    "/branches/{branch_id}/heat-operations/{month}/claims/{episode_id}",
    response_model=HeatQualityCaseDTO, operation_id="recordHeatPayment",
    summary="Записать подтверждение или получение перерасчёта",
    dependencies=[Depends(enforce_write_rate_limit)], responses=ML_WRITE_ERRORS,
)
def record_heat_payment(
    branch_id: UUID, month: HeatMonth, episode_id: Annotated[str, Path(pattern=r"^[a-f0-9]{24}$")],
    body: HeatPaymentDTO, request: Request, settings: AppSettings, auth: TaskWriter,
):
    return SourceHeatOperations(ml_demo(settings, auth)).record_payment(
        branch_id, month, episode_id, body, request.state.request_id,
    )


@router.get(
    "/analytics/source-heat-finance", response_model=HeatNetworkMoneyDTO,
    operation_id="getHeatFinancialTotals", summary="Расчётные требования и полученный перерасчёт",
    responses=ML_ERRORS,
)
def get_heat_financial_totals(
    month: Annotated[str, Query(pattern=MONTH_PATTERN)],
    settings: AppSettings, auth: AnalyticsReader,
    region_id: UUID | None = None, settlement_id: UUID | None = None, branch_id: UUID | None = None,
):
    operations = SourceHeatOperations(ml_demo(settings, auth))
    return operations.totals(month, region_id, settlement_id, branch_id)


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
    if result.peer_based:
        columns = [
            *columns[:6],
            ReportColumn("expected", "Норма по аналогам, Гкал", "decimal"),
            ReportColumn("threshold", "Порог проверки, Гкал", "decimal"),
            ReportColumn("excess_cost", "Стоимость лишнего тепла, ₽", "decimal"),
            ReportColumn("review", "Статус проверки", "text"),
            ReportColumn("advice", "Действие для проверки", "text"),
        ]
        return columns, [
            {col.key: getattr(row, col.key) if index < 6 else getattr(row.peers, col.key, None)
             for index, col in enumerate(columns)}
            for row in result.items
        ], result.month
    return columns, [
        {col.key: getattr(row, col.key) for col in columns} for row in result.items
    ], result.month
