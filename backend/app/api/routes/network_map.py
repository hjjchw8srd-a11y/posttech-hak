from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import get_app_settings, get_clock, get_uow, require_permission
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.schemas.network_map import MapNode, MapResponse, MapStatus
from app.services.auth import AuthenticatedContext
from app.services.network_map import NetworkMapService
from app.storage.json_uow import JsonUnitOfWork
from app.storage.postgres_telemetry import telemetry_store

router = APIRouter(prefix="/api/v1/network-map", tags=["Карта сети"])
Auth = Annotated[AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))]
Month = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
OptionalMonth = Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]

_service_lock = Lock()


def service(
    request: Request,
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> NetworkMapService:
    if not hasattr(request.app.state, "network_map"):
        with _service_lock:
            if not hasattr(request.app.state, "network_map"):
                request.app.state.network_map = NetworkMapService(
                    uow, settings.data_dir, settings.state_file.with_suffix(".telemetry.sqlite3"),
                    settings.demo_mode and settings.zont_mode == "demo", settings.zont_mode,
                    telemetry_store=telemetry_store(settings),
                )
    return request.app.state.network_map


@router.get("", response_model=MapResponse, operation_id="getNetworkMap")
def view(
    auth: Auth,
    clock: Annotated[Clock, Depends(get_clock)],
    maps: Annotated[NetworkMapService, Depends(service)],
    month: OptionalMonth = None,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    branch_id: UUID | None = None,
    network_id: UUID | None = None,
    status: MapStatus | None = None,
    active_only: bool = False,
    direction: Literal["leaders", "attention"] = "leaders",
    mode: Literal["geography", "networks"] = "geography",
):
    return maps.view(
        auth,
        month,
        clock.now(),
        region_id,
        settlement_id,
        branch_id,
        network_id,
        status,
        active_only,
        direction,
        mode,
    )


@router.get("/search", response_model=list[MapNode], operation_id="searchNetworkMap")
def search(
    auth: Auth,
    month: Month,
    clock: Annotated[Clock, Depends(get_clock)],
    maps: Annotated[NetworkMapService, Depends(service)],
    q: Annotated[str, Query(min_length=1, max_length=200)],
    status: MapStatus | None = None,
    active_only: bool = False,
    network_id: UUID | None = None,
):
    return maps.search(auth, month, clock.now(), q, status, active_only, network_id)


@router.get("/top", response_model=list[MapNode], operation_id="getNetworkMapTop")
def top(
    auth: Auth,
    clock: Annotated[Clock, Depends(get_clock)],
    maps: Annotated[NetworkMapService, Depends(service)],
    month: OptionalMonth = None,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    network_id: UUID | None = None,
    status: MapStatus | None = None,
    active_only: bool = False,
    direction: Literal["leaders", "attention"] = "leaders",
):
    return maps.top(
        auth,
        month,
        clock.now(),
        region_id=region_id,
        settlement_id=settlement_id,
        network_id=network_id,
        status=status,
        active_only=active_only,
        direction=direction,
    )


@router.get("/branches", response_model=list[MapNode], operation_id="getNetworkMapBranches")
def branches(
    auth: Auth,
    clock: Annotated[Clock, Depends(get_clock)],
    maps: Annotated[NetworkMapService, Depends(service)],
    month: OptionalMonth = None,
    region_id: UUID | None = None,
    settlement_id: UUID | None = None,
    network_id: UUID | None = None,
    status: MapStatus | None = None,
    active_only: bool = False,
):
    return maps.view(
        auth,
        month,
        clock.now(),
        region_id=region_id,
        settlement_id=settlement_id,
        network_id=network_id,
        status=status,
        active_only=active_only,
        force_branches=True,
        include_ranking=False,
    ).nodes
