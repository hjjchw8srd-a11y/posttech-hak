from dataclasses import replace
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_app_settings,
    get_clock,
    get_uow,
    require_permission,
)
from app.config import Settings
from app.domain.access import PermissionAction, authorize_role_action
from app.domain.access_scope import build_access_scope
from app.domain.calculations import parse_month_ym
from app.domain.clock import Clock, resolve_timezone
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    MonthlyReceiptRecord,
    NotFoundError,
    ReadSnapshot,
    ResourceTypeRecord,
    StaleVersionError,
    ValidationDomainError,
)
from app.schemas.receipts import ReceiptDTO, ReceiptForecastDTO, ReceiptWriteDTO
from app.services.auth import AuthenticatedContext
from app.services.catalogs import make_audit_record
from app.services.receipt_forecast import forecast_receipt
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")
ReadAuth = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.BRANCH_READ))
]
WriteAuth = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.IMPORT_WRITE))
]
MonthQuery = Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


def own_branch(auth: AuthenticatedContext, branch_id: UUID) -> BranchRecord:
    if auth.scope.allows_branch_id(branch_id):
        for branch in auth.snapshot.branches:
            if branch.id == branch_id and branch.archived_at is None:
                return branch
    raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")


def active_resource(snapshot: ReadSnapshot, resource_type_id: UUID) -> ResourceTypeRecord:
    for resource in snapshot.resource_types:
        if (
            resource.id == resource_type_id
            and resource.archived_at is None
            and resource.active
            and resource.analytic_kind is not AnalyticKind.CUSTOM
        ):
            return resource
    raise NotFoundError("RESOURCE_NOT_FOUND", "Ресурс не найден.")


@router.get("/branches/{branch_id}/receipts", operation_id="listBranchReceipts")
def list_branch_receipts(
    branch_id: UUID,
    month: MonthQuery,
    auth: ReadAuth,
    response: Response,
) -> list[ReceiptDTO]:
    own_branch(auth, branch_id)
    parse_month_ym(month)
    response.headers["Cache-Control"] = "private, no-store"
    return [
        ReceiptDTO.from_record(receipt)
        for receipt in auth.snapshot.monthly_receipts
        if receipt.branch_id == branch_id and receipt.month == month and receipt.archived_at is None
    ]


@router.put("/branches/{branch_id}/receipts/{resource_type_id}", operation_id="saveBranchReceipt")
def save_branch_receipt(
    branch_id: UUID,
    resource_type_id: UUID,
    month: MonthQuery,
    payload: ReceiptWriteDTO,
    auth: WriteAuth,
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
    request: Request,
) -> ReceiptDTO:
    own_branch(auth, branch_id)
    parse_month_ym(month)
    now = clock.now()
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        user = next(
            (
                u
                for u in snapshot.users
                if u.id == auth.user.id and u.active and u.archived_at is None
            ),
            None,
        )
        if user is None:
            raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")
        scope = build_access_scope(user, snapshot)
        authorize_role_action(scope, PermissionAction.IMPORT_WRITE)
        branch = tx.branches.get(branch_id, scope, include_archived=False)
        if branch is None:
            raise NotFoundError("BRANCH_NOT_FOUND", "Отделение не найдено.")
        if month > now.astimezone(resolve_timezone(branch.timezone)).strftime("%Y-%m"):
            raise ValidationDomainError("FUTURE_PERIOD", "Квитанция относится к будущему месяцу.")
        active_resource(snapshot, resource_type_id)

        receipt_id = uuid5(branch_id, f"receipt:{resource_type_id}:{month}")
        previous = tx.monthly_receipts.get(receipt_id, scope)
        amounts = (payload.quantity, payload.cost_rub)
        if previous and amounts == (previous.quantity, previous.cost_rub):
            return ReceiptDTO.from_record(previous)
        if previous is None:
            record = MonthlyReceiptRecord(
                receipt_id,
                1,
                now,
                now,
                None,
                branch_id,
                resource_type_id,
                month,
                payload.quantity,
                payload.cost_rub,
            )
            tx.monthly_receipts.add(record, scope)
        else:
            if previous.version != payload.expected_version:
                raise StaleVersionError("STALE_VERSION", "Квитанция изменилась. Обновите данные.")
            record = tx.monthly_receipts.update(
                replace(
                    previous,
                    quantity=payload.quantity,
                    cost_rub=payload.cost_rub,
                    updated_at=now,
                ),
                scope,
                expected_version=previous.version,
            )
        result = ReceiptDTO.from_record(record)
        tx.append_audit(
            make_audit_record(
                actor_id=user.id,
                action="receipt.save",
                entity_type="monthly_receipt",
                entity_id=record.id,
                before=ReceiptDTO.from_record(previous).model_dump(mode="json")
                if previous
                else None,
                after=result.model_dump(mode="json"),
                request_id=request.state.request_id,
                now=now,
            )
        )
        tx.commit()
        return result


@router.get("/branches/{branch_id}/receipt-forecast", operation_id="forecastFromBranchReceipt")
def forecast_from_branch_receipt(
    branch_id: UUID,
    resource_type_id: UUID,
    month: MonthQuery,
    auth: WriteAuth,
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
    response: Response,
) -> ReceiptForecastDTO:
    branch = own_branch(auth, branch_id)
    resource = active_resource(auth.snapshot, resource_type_id)
    response.headers["Cache-Control"] = "private, no-store"
    return forecast_receipt(settings, uow.dataset_base, auth, branch, resource, month, clock.now())
