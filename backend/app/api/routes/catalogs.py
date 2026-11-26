import re
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.errors import PreconditionRequiredError
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.domain.common import ValidationDomainError
from app.schemas.catalogs import (
    BranchTypeCreateDTO,
    BranchTypeDTO,
    BranchTypeListDTO,
    BranchTypePatchDTO,
    ContractorCreateDTO,
    ContractorDTO,
    ContractorListDTO,
    ContractorPatchDTO,
    EquipmentTypeCreateDTO,
    EquipmentTypeDTO,
    EquipmentTypeListDTO,
    EquipmentTypePatchDTO,
    MaintenanceTypeCreateDTO,
    MaintenanceTypeDTO,
    MaintenanceTypeListDTO,
    MaintenanceTypePatchDTO,
    ResourceTypeCreateDTO,
    ResourceTypeDTO,
    ResourceTypeListDTO,
    ResourceTypePatchDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import CatalogsService
from app.storage.json_uow import JsonUnitOfWork

IF_MATCH_PATTERN = re.compile(r'^"([1-9][0-9]*)"$')

router = APIRouter(prefix="/api/v1")


def require_if_match(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int:
    if if_match is None or not if_match.strip():
        raise PreconditionRequiredError(
            "PRECONDITION_REQUIRED",
            "Для выполнения операции требуется заголовок If-Match.",
        )
    match = IF_MATCH_PATTERN.match(if_match.strip())
    if match is None:
        raise ValidationDomainError(
            "INVALID_IF_MATCH",
            "Заголовок If-Match должен содержать номер версии в кавычках.",
        )
    return int(match.group(1))


def get_catalogs_service(uow: Annotated[JsonUnitOfWork, Depends(get_uow)]) -> CatalogsService:
    return CatalogsService(uow)


def _register_catalog_routes(
    *,
    path: str,
    catalog_key: str,
    resource_name: str,
    summary_label: str,
    dto_cls: type[Any],
    create_cls: type[Any],
    patch_cls: type[Any],
    list_cls: type[Any],
) -> None:
    @router.get(
        path,
        response_model=list_cls,
        operation_id=f"list{resource_name}",
        summary=f"Список: {summary_label}",
    )
    def list_items(
        auth: Annotated[
            AuthenticatedContext, Depends(require_permission(PermissionAction.CATALOG_READ))
        ],
        service: Annotated[CatalogsService, Depends(get_catalogs_service)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        q: Annotated[str | None, Query(max_length=200)] = None,
        sort: Annotated[str | None, Query(max_length=2000)] = None,
    ) -> Any:
        page = service.list_catalog(
            auth,
            catalog_key,
            q=q,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return list_cls(
            items=page.items,
            total=page.total,
            limit=page.limit,
            offset=page.offset,
            revision=page.revision,
        )

    @router.post(
        path,
        response_model=dto_cls,
        status_code=201,
        operation_id=f"create{resource_name}",
        summary=f"Создать: {summary_label}",
    )
    def create_item(
        payload: create_cls,
        request: Request,
        response: Response,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
        auth: Annotated[
            AuthenticatedContext, Depends(require_permission(PermissionAction.CATALOG_WRITE))
        ],
        _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
        clock: Annotated[Clock, Depends(get_clock)],
        service: Annotated[CatalogsService, Depends(get_catalogs_service)],
    ) -> Any:
        outcome = service.create_catalog_item(
            auth,
            catalog_key,
            payload,
            idempotency_key=idempotency_key,
            route=f"POST {path}",
            request_id=request.state.request_id,
            now=clock.now(),
        )
        response.headers["ETag"] = f'"{outcome.version}"'
        return outcome.dto

    @router.get(
        f"{path}/{{id}}",
        response_model=dto_cls,
        operation_id=f"get{resource_name}",
        summary=f"Получить: {summary_label}",
    )
    def get_item(
        id: UUID,
        response: Response,
        auth: Annotated[
            AuthenticatedContext, Depends(require_permission(PermissionAction.CATALOG_READ))
        ],
        service: Annotated[CatalogsService, Depends(get_catalogs_service)],
    ) -> Any:
        dto = service.get_catalog_item(auth, catalog_key, id)
        response.headers["ETag"] = f'"{dto.version}"'
        return dto

    @router.patch(
        f"{path}/{{id}}",
        response_model=dto_cls,
        operation_id=f"update{resource_name}",
        summary=f"Обновить: {summary_label}",
    )
    def update_item(
        id: UUID,
        payload: patch_cls,
        request: Request,
        response: Response,
        auth: Annotated[
            AuthenticatedContext, Depends(require_permission(PermissionAction.CATALOG_WRITE))
        ],
        _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
        expected_version: Annotated[int, Depends(require_if_match)],
        clock: Annotated[Clock, Depends(get_clock)],
        service: Annotated[CatalogsService, Depends(get_catalogs_service)],
    ) -> Any:
        outcome = service.update_catalog_item(
            auth,
            catalog_key,
            id,
            payload,
            expected_version=expected_version,
            request_id=request.state.request_id,
            now=clock.now(),
        )
        response.headers["ETag"] = f'"{outcome.version}"'
        return outcome.dto

    @router.delete(
        f"{path}/{{id}}",
        status_code=204,
        operation_id=f"archive{resource_name}",
        summary=f"Архивировать: {summary_label}",
    )
    def archive_item(
        id: UUID,
        request: Request,
        auth: Annotated[
            AuthenticatedContext, Depends(require_permission(PermissionAction.CATALOG_WRITE))
        ],
        _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
        expected_version: Annotated[int, Depends(require_if_match)],
        clock: Annotated[Clock, Depends(get_clock)],
        service: Annotated[CatalogsService, Depends(get_catalogs_service)],
    ) -> Response:
        service.archive_catalog_item(
            auth,
            catalog_key,
            id,
            expected_version=expected_version,
            request_id=request.state.request_id,
            now=clock.now(),
        )
        return Response(status_code=204)


_register_catalog_routes(
    path="/catalogs/branch-types",
    catalog_key="branch_types",
    resource_name="BranchType",
    summary_label="типы отделений",
    dto_cls=BranchTypeDTO,
    create_cls=BranchTypeCreateDTO,
    patch_cls=BranchTypePatchDTO,
    list_cls=BranchTypeListDTO,
)
_register_catalog_routes(
    path="/catalogs/equipment-types",
    catalog_key="equipment_types",
    resource_name="EquipmentType",
    summary_label="типы оборудования",
    dto_cls=EquipmentTypeDTO,
    create_cls=EquipmentTypeCreateDTO,
    patch_cls=EquipmentTypePatchDTO,
    list_cls=EquipmentTypeListDTO,
)
_register_catalog_routes(
    path="/catalogs/resource-types",
    catalog_key="resource_types",
    resource_name="ResourceType",
    summary_label="типы ресурсов",
    dto_cls=ResourceTypeDTO,
    create_cls=ResourceTypeCreateDTO,
    patch_cls=ResourceTypePatchDTO,
    list_cls=ResourceTypeListDTO,
)
_register_catalog_routes(
    path="/catalogs/maintenance-types",
    catalog_key="maintenance_types",
    resource_name="MaintenanceType",
    summary_label="виды работ",
    dto_cls=MaintenanceTypeDTO,
    create_cls=MaintenanceTypeCreateDTO,
    patch_cls=MaintenanceTypePatchDTO,
    list_cls=MaintenanceTypeListDTO,
)
_register_catalog_routes(
    path="/catalogs/contractors",
    catalog_key="contractors",
    resource_name="Contractor",
    summary_label="подрядчики",
    dto_cls=ContractorDTO,
    create_cls=ContractorCreateDTO,
    patch_cls=ContractorPatchDTO,
    list_cls=ContractorListDTO,
)
