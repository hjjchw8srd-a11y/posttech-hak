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
from app.domain.common import CustomFieldEntityType
from app.schemas.branches import BranchDTO, EquipmentDTO, TaskDTO
from app.schemas.custom_fields import (
    CustomFieldCreateDTO,
    CustomFieldDTO,
    CustomFieldListDTO,
    CustomFieldPatchDTO,
    CustomValuesDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.custom_fields import CustomFieldsService
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")


def get_custom_fields_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
) -> CustomFieldsService:
    return CustomFieldsService(uow)


@router.get(
    "/custom-fields",
    response_model=CustomFieldListDTO,
    operation_id="listCustomField",
    summary="Список определений пользовательских полей",
)
def list_custom_fields(
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_FIELD_DEF_READ))
    ],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str | None, Query(max_length=2000)] = None,
    entity_type: Annotated[CustomFieldEntityType | None, Query()] = None,
) -> CustomFieldListDTO:
    page = service.list_definitions(
        auth,
        entity_type=entity_type,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return CustomFieldListDTO(
        items=page.items,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        revision=page.revision,
    )


@router.post(
    "/custom-fields",
    response_model=CustomFieldDTO,
    status_code=201,
    operation_id="createCustomField",
    summary="Создать определение пользовательского поля",
)
def create_custom_field(
    payload: CustomFieldCreateDTO,
    request: Request,
    response: Response,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_FIELD_DEF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomFieldDTO:
    outcome = service.create_definition(
        auth,
        payload,
        idempotency_key=idempotency_key,
        route="POST /custom-fields",
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    return outcome.dto


@router.get(
    "/custom-fields/{id}",
    response_model=CustomFieldDTO,
    operation_id="getCustomField",
    summary="Получить определение пользовательского поля",
)
def get_custom_field(
    id: UUID,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_FIELD_DEF_READ))
    ],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomFieldDTO:
    dto = service.get_definition(auth, id)
    response.headers["ETag"] = f'"{dto.version}"'
    return dto


@router.patch(
    "/custom-fields/{id}",
    response_model=CustomFieldDTO,
    operation_id="updateCustomField",
    summary="Обновить определение пользовательского поля",
)
def update_custom_field(
    id: UUID,
    payload: CustomFieldPatchDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_FIELD_DEF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomFieldDTO:
    outcome = service.update_definition(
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
    "/custom-fields/{id}",
    status_code=204,
    operation_id="archiveCustomField",
    summary="Архивировать определение пользовательского поля",
)
def archive_custom_field(
    id: UUID,
    request: Request,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_FIELD_DEF_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> Response:
    service.archive_definition(
        auth,
        id,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    return Response(status_code=204)


@router.get(
    "/branches/{id}/custom-values",
    response_model=CustomValuesDTO,
    operation_id="getBranchValues",
    summary="Получить значения пользовательских полей отделения",
)
def get_branch_custom_values(
    id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_READ))
    ],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomValuesDTO:
    return service.get_entity_custom_values(auth, CustomFieldEntityType.BRANCH, id)


@router.put(
    "/branches/{id}/custom-values",
    response_model=BranchDTO,
    operation_id="setBranchValues",
    summary="Установить значения пользовательских полей отделения",
)
def put_branch_custom_values(
    id: UUID,
    payload: CustomValuesDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> BranchDTO:
    outcome = service.put_entity_custom_values(
        auth,
        CustomFieldEntityType.BRANCH,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    assert isinstance(outcome.dto, BranchDTO)
    return outcome.dto


@router.get(
    "/equipment/{id}/custom-values",
    response_model=CustomValuesDTO,
    operation_id="getEquipmentValues",
    summary="Получить значения пользовательских полей оборудования",
)
def get_equipment_custom_values(
    id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_READ))
    ],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomValuesDTO:
    return service.get_entity_custom_values(auth, CustomFieldEntityType.EQUIPMENT, id)


@router.put(
    "/equipment/{id}/custom-values",
    response_model=EquipmentDTO,
    operation_id="setEquipmentValues",
    summary="Установить значения пользовательских полей оборудования",
)
def put_equipment_custom_values(
    id: UUID,
    payload: CustomValuesDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> EquipmentDTO:
    outcome = service.put_entity_custom_values(
        auth,
        CustomFieldEntityType.EQUIPMENT,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    assert isinstance(outcome.dto, EquipmentDTO)
    return outcome.dto


@router.get(
    "/tasks/{id}/custom-values",
    response_model=CustomValuesDTO,
    operation_id="getTaskValues",
    summary="Получить значения пользовательских полей работы",
)
def get_task_custom_values(
    id: UUID,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_READ))
    ],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> CustomValuesDTO:
    return service.get_entity_custom_values(auth, CustomFieldEntityType.TASK, id)


@router.put(
    "/tasks/{id}/custom-values",
    response_model=TaskDTO,
    operation_id="setTaskValues",
    summary="Установить значения пользовательских полей работы",
)
def put_task_custom_values(
    id: UUID,
    payload: CustomValuesDTO,
    request: Request,
    response: Response,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.CUSTOM_VALUE_WRITE))
    ],
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    expected_version: Annotated[int, Depends(require_if_match)],
    clock: Annotated[Clock, Depends(get_clock)],
    service: Annotated[CustomFieldsService, Depends(get_custom_fields_service)],
) -> TaskDTO:
    outcome = service.put_entity_custom_values(
        auth,
        CustomFieldEntityType.TASK,
        id,
        payload,
        expected_version=expected_version,
        request_id=request.state.request_id,
        now=clock.now(),
    )
    response.headers["ETag"] = f'"{outcome.version}"'
    assert isinstance(outcome.dto, TaskDTO)
    return outcome.dto
