from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies import get_app_settings, get_clock
from app.api.routes.engineering import ClockDep, ReadAuth, Uow, WriteAuth, WriteLimit
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.calculations import month_period_bounds_utc
from app.domain.clock import Clock
from app.domain.common import EquipmentRecord, ForbiddenError, NotFoundError, RoleCode
from app.schemas.improvements import Month, Resource
from app.schemas.service_requests import RequestCreateDTO, ServiceRequestDTO
from app.schemas.telemetry import (
    BoilerEvent,
    EventReceipt,
    FaultCode,
    GatewayCredential,
    GatewayRegistration,
    Incident,
    MonitoringView,
    TelemetryNotices,
)
from app.services.auth import SlidingWindowRateLimiter
from app.services.service_requests import ServiceRequestsService, request_dto
from app.services.technical_condition import engineering_branch, engineering_scope, equipment_for
from app.storage.boiler_telemetry import BoilerTelemetryStore

INGRESS_PATH = "/api/v1/telemetry/events"
router = APIRouter(prefix="/api/v1/telemetry", tags=["Мониторинг оборудования"])
GatewayAuth = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


def store_for(settings: Settings) -> BoilerTelemetryStore:
    return BoilerTelemetryStore(
        settings.state_file.with_suffix(".telemetry.sqlite3"),
        include_simulated=settings.demo_mode and settings.zont_mode == "demo",
        monitor_mode=settings.zont_mode,
    )


def equipment_scope(snapshot, scope, branch_id=None, equipment_id=None):
    branches = {
        row.id
        for row in snapshot.branches
        if row.archived_at is None
        and scope.allows_branch_id(row.id)
        and (branch_id is None or row.id == branch_id)
    }
    return {
        row.id: row.name
        for row in snapshot.equipment
        if row.branch_id in branches
        and row.archived_at is None
        and (equipment_id is None or row.id == equipment_id)
    }


def existing_links(snapshot):
    return {
        UUID(record.data["telemetry_incident_id"]): record.id
        for record in snapshot.service_requests
        if record.data.get("telemetry_incident_id") and record.archived_at is None
    }


@router.post(
    "/events", response_model=EventReceipt, status_code=202, operation_id="ingestBoilerEvent"
)
def ingest(
    payload: BoilerEvent,
    request: Request,
    credentials: GatewayAuth,
    settings: AppSettings,
    clock: Annotated[Clock, Depends(get_clock)],
):
    if credentials is None:
        raise ForbiddenError("INVALID_GATEWAY", "Укажите отдельный ключ шлюза.")
    state = request.app.state
    limiter = getattr(state, "telemetry_rate_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(clock, limit=120)
        state.telemetry_rate_limiter = limiter
    return store_for(settings).ingest(
        credentials.credentials, payload, clock.now(), limiter.check_and_consume
    )


@router.post(
    "/branches/{branch_id}/devices",
    response_model=GatewayCredential,
    status_code=201,
    operation_id="registerTelemetryDevice",
)
def register(
    branch_id: UUID,
    payload: GatewayRegistration,
    auth: WriteAuth,
    settings: AppSettings,
    uow: Uow,
    clock: ClockDep,
    _: WriteLimit,
):
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
        if scope.role_code != RoleCode.NETWORK_OWNER:
            raise ForbiddenError("FORBIDDEN", "Подключить шлюз может владелец сети.")
        branch = engineering_branch(snapshot, scope, branch_id)
        item = equipment_for(snapshot, branch.id, payload.equipment_id)
        if not any(
            t.id == item.equipment_type_id
            and t.code == "boiler"
            and t.active
            and t.archived_at is None
            for t in snapshot.equipment_types
        ):
            raise NotFoundError("BOILER_REQUIRED", "Выберите котёл из паспорта ОПС.")
        return store_for(settings).register(branch.id, payload, clock.now())


@router.post(
    "/branches/{branch_id}/demo-device",
    response_model=GatewayCredential,
    status_code=201,
    operation_id="registerDemoTelemetryDevice",
)
def demo(
    branch_id: UUID,
    auth: WriteAuth,
    settings: AppSettings,
    uow: Uow,
    clock: ClockDep,
    _: WriteLimit,
):
    if not settings.demo_mode or settings.zont_mode == "real":
        raise NotFoundError("NOT_FOUND", "Демонстрационное устройство недоступно.")
    now = clock.now()
    equipment_id = uuid5(branch_id, "simulated-boiler")
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
        branch = engineering_branch(snapshot, scope, branch_id)
        existing = tx.equipment.get(equipment_id, scope, include_archived=True)
        if existing and existing.archived_at:
            raise NotFoundError("NOT_FOUND", "Демонстрационный котёл архивирован.")
        if existing is None:
            boiler = next(t for t in snapshot.equipment_types if t.code == "boiler" and t.active)
            tx.equipment.add(
                EquipmentRecord(
                    equipment_id,
                    1,
                    now,
                    now,
                    None,
                    branch.id,
                    "Демо-котёл",
                    boiler.id,
                    None,
                    None,
                ),
                scope,
            )
    return store_for(settings).register(
        branch_id,
        GatewayRegistration(
            equipment_id=equipment_id,
            external_id="demo-boiler",
            interval_seconds=60,
            codes={
                "SIM_LOCKOUT": FaultCode(
                    label="Аварийная блокировка котла (демо)", severity="critical"
                )
            },
            infer_heat_interruptions=True,
        ),
        now,
        simulated=True,
    )


@router.get(
    "/branches/{branch_id}",
    response_model=MonitoringView,
    operation_id="equipmentMonitoring",
)
def monitoring(
    branch_id: UUID,
    month: Month,
    auth: ReadAuth,
    settings: AppSettings,
    clock: ClockDep,
    equipment_id: UUID | None = None,
    resource: Resource | None = None,
):
    scope = engineering_scope(auth, auth.snapshot, PermissionAction.ENGINEERING_READ)
    branch = engineering_branch(auth.snapshot, scope, branch_id)
    if equipment_id:
        equipment_for(auth.snapshot, branch.id, equipment_id)
    start, end = month_period_bounds_utc(month, branch.timezone)
    equipment = (
        {}
        if resource == "water"
        else equipment_scope(auth.snapshot, scope, branch.id, equipment_id)
    )
    return store_for(settings).view(
        branch.id,
        scope.user_id,
        equipment,
        existing_links(auth.snapshot),
        start,
        end,
        clock.now(),
    )


@router.get(
    "/notifications", response_model=TelemetryNotices, operation_id="telemetryNotifications"
)
def notices(auth: ReadAuth, settings: AppSettings):
    scope = engineering_scope(auth, auth.snapshot, PermissionAction.ENGINEERING_READ)
    items, total = store_for(settings).notices(
        scope.user_id,
        equipment_scope(auth.snapshot, scope),
        existing_links(auth.snapshot),
    )
    branches = {b.id: b for b in auth.snapshot.branches}
    return TelemetryNotices(items=[item.model_copy(update={
        "postal_code": branches[item.branch_id].postal_code,
        "address": branches[item.branch_id].address,
    }) for item in items if item.branch_id in branches], total=total)


@router.post(
    "/incidents/{incident_id}/read",
    response_model=Incident,
    operation_id="acknowledgeTelemetryIncident",
)
def acknowledge(
    incident_id: UUID, auth: WriteAuth, settings: AppSettings, clock: ClockDep, _: WriteLimit
):
    scope = engineering_scope(auth, auth.snapshot, PermissionAction.ENGINEERING_WRITE)
    return store_for(settings).acknowledge(
        incident_id,
        scope.user_id,
        equipment_scope(auth.snapshot, scope),
        existing_links(auth.snapshot),
        clock.now(),
    )


@router.post(
    "/incidents/{incident_id}/request",
    response_model=ServiceRequestDTO,
    status_code=201,
    operation_id="requestFromTelemetryIncident",
)
def request_from_incident(
    incident_id: UUID,
    auth: WriteAuth,
    settings: AppSettings,
    uow: Uow,
    clock: ClockDep,
    _: WriteLimit,
):
    store = store_for(settings)
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
        incident = store.get_incident(
            incident_id,
            scope.user_id,
            equipment_scope(snapshot, scope),
            existing_links(snapshot),
        )
        identifier = uuid5(incident.id, "service-request")
        existing = tx.service_requests.get(identifier, scope)
        if existing:
            return request_dto(existing)
        severity = "emergency" if incident.severity == "critical" else "normal"
        detail = f"{incident.equipment}. {incident.title}. {incident.opened_at.isoformat()}."
        if incident.code:
            detail += f" Код {incident.code}."
        payload = RequestCreateDTO(
            branch_id=incident.branch_id,
            equipment_id=incident.equipment_id,
            title=incident.title,
            description=detail,
            priority=severity,
            urgency_reason=incident.title if severity == "emergency" else "",
        )
        return request_dto(
            ServiceRequestsService.create_in_tx(
                tx,
                snapshot,
                scope,
                payload,
                clock.now(),
                record_id=identifier,
                incident_id=incident.id,
            )
        )
