from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_current_auth
from app.api.routes.engineering import AppSettings, ClockDep, Uow, WriteLimit
from app.domain.common import ValidationDomainError
from app.schemas.telemetry import TelemetryNotices
from app.schemas.zont import (
    ConnectionCheck,
    DemoCommand,
    DeviceBinding,
    MonitorDeviceView,
    MonitorHistory,
    MonitorOverview,
    PeriodDays,
)
from app.services.auth import AuthenticatedContext
from app.services.zont_monitoring import MonitoringService
from app.services.zont_provider import ZontError

router = APIRouter(prefix="/api/v1/monitoring", tags=["Мониторинг ZONT"])
Auth = Annotated[AuthenticatedContext, Depends(get_current_auth)]


def monitoring_service(request: Request, settings: AppSettings, uow: Uow, clock: ClockDep):
    if not hasattr(request.app.state, "zont_monitoring"):
        request.app.state.zont_monitoring = MonitoringService(settings, uow, clock)
    service = request.app.state.zont_monitoring
    service.clock = clock
    return service


Monitor = Annotated[MonitoringService, Depends(monitoring_service)]


@router.get("", response_model=MonitorOverview, operation_id="monitoringOverview")
def overview(auth: Auth, service: Monitor):
    return service.overview(auth)


@router.get("/incidents", response_model=TelemetryNotices, operation_id="monitoringIncidents")
def incidents(auth: Auth, service: Monitor):
    return service.incidents(auth)


@router.get(
    "/devices/{identifier}", response_model=MonitorHistory, operation_id="monitoringHistory"
)
def history(identifier: UUID, auth: Auth, service: Monitor, days: PeriodDays = 1):
    return service.history(auth, identifier, days)


@router.post("/sync", response_model=MonitorOverview, operation_id="syncMonitoring")
def sync(auth: Auth, service: Monitor, _: WriteLimit):
    service.run(auth)
    return service.overview(auth)


@router.post("/analyze", response_model=MonitorOverview, operation_id="analyzeMonitoring")
def analyze(auth: Auth, service: Monitor, _: WriteLimit):
    service.run(auth, kind="analysis")
    return service.overview(auth)


@router.post("/demo", response_model=MonitorOverview, operation_id="demoMonitoring")
def demo(command: DemoCommand, auth: Auth, service: Monitor, _: WriteLimit):
    return service.demo_command(auth, command)


@router.post("/connection", response_model=ConnectionCheck, operation_id="checkZontConnection")
def connection(auth: Auth, service: Monitor, _: WriteLimit):
    return service.connection_check(auth)


@router.post(
    "/devices", response_model=MonitorDeviceView, status_code=201, operation_id="bindZontDevice"
)
def bind(payload: DeviceBinding, auth: Auth, service: Monitor, _: WriteLimit):
    try:
        return service.bind(auth, payload)
    except ZontError as exc:
        raise ValidationDomainError(
            exc.code, "Не удалось получить данные ZONT. Проверьте подключение."
        ) from exc
