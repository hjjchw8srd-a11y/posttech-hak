from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.routes.catalogs import require_if_match
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.schemas.resources import (
    MeterCreateDTO,
    MeterDTO,
    MeterListDTO,
    MeterPatchDTO,
    ReadingCreateDTO,
    ReadingDTO,
    ReadingListDTO,
    ReadingPatchDTO,
    TariffCreateDTO,
    TariffDTO,
    TariffListDTO,
    TariffPatchDTO,
    VisitorCreateDTO,
    VisitorDTO,
    VisitorListDTO,
    VisitorPatchDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.resources import ResourcesService
from app.storage.json_uow import JsonUnitOfWork

MONTH_QUERY_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"

router = APIRouter(prefix="/api/v1")


def get_resources_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> ResourcesService:
    return ResourcesService(uow)


@router.get(
    "/meters",
    response_model=MeterListDTO,
    operation_id="listMeter",
    summary="Список приборов учёта",
)
def list_meters(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.METER_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    meter_id: Annotated[UUID | None, Query()] = None,
) -> MeterListDTO:
    page = service.list_meters(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        meter_id=meter_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return MeterListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/meters",
    response_model=MeterDTO,
    status_code=201,
    operation_id="createMeter",
    summary="Создать прибор учёта",
)
def create_meter(
    payload: MeterCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.METER_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> MeterDTO:
    outcome = service.create_meter(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /meters",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/meters/{id}",
    response_model=MeterDTO,
    operation_id="getMeter",
    summary="Получить прибор учёта",
)
def get_meter(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.METER_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> MeterDTO:
    dto = service.get_meter(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/meters/{id}",
    response_model=MeterDTO,
    operation_id="updateMeter",
    summary="Обновить прибор учёта",
)
def update_meter(
    id: UUID,
    payload: MeterPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.METER_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> MeterDTO:
    outcome = service.update_meter(
        auth,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.delete(
    "/meters/{id}",
    status_code=204,
    operation_id="archiveMeter",
    summary="Архивировать прибор учёта",
)
def archive_meter(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.METER_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> Response:
    service.archive_meter(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/readings",
    response_model=ReadingListDTO,
    operation_id="listReading",
    summary="Список показаний приборов учёта",
)
def list_readings(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.READING_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    meter_id: Annotated[UUID | None, Query()] = None,
    month: Annotated[str | None, Query(pattern=MONTH_QUERY_PATTERN)] = None,
) -> ReadingListDTO:
    page = service.list_readings(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        meter_id=meter_id,
        month=month,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return ReadingListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/readings",
    response_model=ReadingDTO,
    status_code=201,
    operation_id="createReading",
    summary="Внести показание прибора учёта",
)
def create_reading(
    payload: ReadingCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.READING_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> ReadingDTO:
    outcome = service.create_reading(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /readings",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/readings/{id}",
    response_model=ReadingDTO,
    operation_id="getReading",
    summary="Получить показание прибора учёта",
)
def get_reading(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.READING_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> ReadingDTO:
    dto = service.get_reading(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/readings/{id}",
    response_model=ReadingDTO,
    operation_id="updateReading",
    summary="Скорректировать показание прибора учёта",
)
def update_reading(
    id: UUID,
    payload: ReadingPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.READING_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> ReadingDTO:
    outcome = service.update_reading(
        auth,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.delete(
    "/readings/{id}",
    status_code=204,
    operation_id="archiveReading",
    summary="Архивировать показание прибора учёта",
)
def archive_reading(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.READING_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> Response:
    service.archive_reading(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/tariffs",
    response_model=TariffListDTO,
    operation_id="listTariff",
    summary="Список тарифов на ресурсы",
)
def list_tariffs(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TARIFF_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    resource_id: Annotated[str | None, Query(max_length=2000)] = None,
    meter_id: Annotated[UUID | None, Query()] = None,
) -> TariffListDTO:
    page = service.list_tariffs(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        resource_id=resource_id,
        meter_id=meter_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return TariffListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/tariffs",
    response_model=TariffDTO,
    status_code=201,
    operation_id="createTariff",
    summary="Создать тариф",
)
def create_tariff(
    payload: TariffCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TARIFF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> TariffDTO:
    outcome = service.create_tariff(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /tariffs",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/tariffs/{id}",
    response_model=TariffDTO,
    operation_id="getTariff",
    summary="Получить тариф",
)
def get_tariff(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TARIFF_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> TariffDTO:
    dto = service.get_tariff(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/tariffs/{id}",
    response_model=TariffDTO,
    operation_id="updateTariff",
    summary="Обновить тариф",
)
def update_tariff(
    id: UUID,
    payload: TariffPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TARIFF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> TariffDTO:
    outcome = service.update_tariff(
        auth,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.delete(
    "/tariffs/{id}",
    status_code=204,
    operation_id="archiveTariff",
    summary="Архивировать тариф",
)
def archive_tariff(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.TARIFF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> Response:
    service.archive_tariff(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/visitors",
    response_model=VisitorListDTO,
    operation_id="listVisitor",
    summary="Список посещаемости отделений",
)
def list_visitors(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.VISITOR_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
    month: Annotated[str | None, Query(pattern=MONTH_QUERY_PATTERN)] = None,
) -> VisitorListDTO:
    page = service.list_visitors(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        month=month,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return VisitorListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/visitors",
    response_model=VisitorDTO,
    status_code=201,
    operation_id="createVisitor",
    summary="Добавить посещаемость за месяц",
)
def create_visitor(
    payload: VisitorCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.VISITOR_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> VisitorDTO:
    outcome = service.create_visitor(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /visitors",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/visitors/{id}",
    response_model=VisitorDTO,
    operation_id="getVisitor",
    summary="Получить запись посещаемости",
)
def get_visitor(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.VISITOR_READ))
    ],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> VisitorDTO:
    dto = service.get_visitor(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/visitors/{id}",
    response_model=VisitorDTO,
    operation_id="updateVisitor",
    summary="Обновить посещаемость",
)
def update_visitor(
    id: UUID,
    payload: VisitorPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.VISITOR_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> VisitorDTO:
    outcome = service.update_visitor(
        auth,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.delete(
    "/visitors/{id}",
    status_code=204,
    operation_id="archiveVisitor",
    summary="Архивировать запись посещаемости",
)
def archive_visitor(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.VISITOR_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[ResourcesService, Depends(get_resources_service)],
) -> Response:
    service.archive_visitor(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)
