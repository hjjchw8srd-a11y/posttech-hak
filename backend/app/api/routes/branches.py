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
from app.schemas.branches import (
    BranchCreateDTO,
    BranchDTO,
    BranchListDTO,
    BranchOptionDTO,
    BranchPatchDTO,
    BranchResponsibilityDTO,
    EquipmentCreateDTO,
    EquipmentDTO,
    EquipmentListDTO,
    EquipmentPatchDTO,
    RegionListDTO,
    SettlementListDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.branches import BranchesService
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_branches_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> BranchesService:
    return BranchesService(uow)


@router.get(
    "/regions",
    response_model=RegionListDTO,
    operation_id="listRegion",
    summary="Список доступных регионов",
)
def list_regions(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
) -> RegionListDTO:
    page = service.list_regions(auth, q=q, sort=sort, limit=limit, offset=offset)
    return RegionListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/settlements",
    response_model=SettlementListDTO,
    operation_id="listSettlement",
    summary="Список доступных населённых пунктов",
)
def list_settlements(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    region_id: Annotated[UUID | None, Query()] = None,
) -> SettlementListDTO:
    page = service.list_settlements(
        auth,
        region_id=region_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return SettlementListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.get(
    "/branches/options",
    response_model=list[BranchOptionDTO],
    operation_id="listBranchOptions",
    summary="Доступные отделения для фильтров",
)
def list_branch_options(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> list[BranchOptionDTO]:
    return service.list_branch_options(auth)


@router.get(
    "/branches",
    response_model=BranchListDTO,
    operation_id="listBranch",
    summary="Список отделений почтовой связи",
)
def list_branches(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
) -> BranchListDTO:
    page = service.list_branches(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return BranchListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/branches",
    response_model=BranchDTO,
    status_code=201,
    operation_id="createBranch",
    summary="Создать отделение почтовой связи",
)
def create_branch(
    payload: BranchCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> BranchDTO:
    outcome = service.create_branch(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /branches",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/branches/{id}",
    response_model=BranchDTO,
    operation_id="getBranch",
    summary="Паспорт отделения почтовой связи",
)
def get_branch(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> BranchDTO:
    dto = service.get_branch(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.get(
    "/branches/{id}/responsible-users",
    response_model=BranchResponsibilityDTO,
    operation_id="getBranchResponsibility",
    summary="Ответственный и доступные кандидаты отделения",
)
def get_branch_responsibility(
    id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> BranchResponsibilityDTO:
    return service.get_responsibility(auth, id)


@router.patch(
    "/branches/{id}",
    response_model=BranchDTO,
    operation_id="updateBranch",
    summary="Обновить данные отделения",
)
def update_branch(
    id: UUID,
    payload: BranchPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> BranchDTO:
    outcome = service.update_branch(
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
    "/branches/{id}",
    status_code=204,
    operation_id="archiveBranch",
    summary="Архивировать отделение",
)
def archive_branch(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> Response:
    service.archive_branch(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/equipment",
    response_model=EquipmentListDTO,
    operation_id="listEquipment",
    summary="Список инженерного оборудования",
)
def list_equipment(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EQUIPMENT_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    branch_id: Annotated[UUID | None, Query()] = None,
    region_id: Annotated[UUID | None, Query()] = None,
    settlement_id: Annotated[UUID | None, Query()] = None,
) -> EquipmentListDTO:
    page = service.list_equipment(
        auth,
        branch_id=branch_id,
        region_id=region_id,
        settlement_id=settlement_id,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return EquipmentListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/equipment",
    response_model=EquipmentDTO,
    status_code=201,
    operation_id="createEquipment",
    summary="Добавить оборудование",
)
def create_equipment(
    payload: EquipmentCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EQUIPMENT_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> EquipmentDTO:
    outcome = service.create_equipment(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /equipment",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/equipment/{id}",
    response_model=EquipmentDTO,
    operation_id="getEquipment",
    summary="Карточка оборудования",
)
def get_equipment(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EQUIPMENT_READ))
    ],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> EquipmentDTO:
    dto = service.get_equipment(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/equipment/{id}",
    response_model=EquipmentDTO,
    operation_id="updateEquipment",
    summary="Обновить оборудование",
)
def update_equipment(
    id: UUID,
    payload: EquipmentPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EQUIPMENT_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> EquipmentDTO:
    outcome = service.update_equipment(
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
    "/equipment/{id}",
    status_code=204,
    operation_id="archiveEquipment",
    summary="Архивировать оборудование",
)
def archive_equipment(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.EQUIPMENT_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[BranchesService, Depends(get_branches_service)],
) -> Response:
    service.archive_equipment(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)
