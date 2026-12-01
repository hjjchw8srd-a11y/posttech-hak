from dataclasses import replace
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile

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
from app.domain.calculations import format_decimal_up_to_6, parse_month_ym
from app.domain.clock import Clock, resolve_timezone
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    EquipmentRecord,
    MonthlyReceiptRecord,
    NotFoundError,
    ReadSnapshot,
    ResourceTypeRecord,
    StaleVersionError,
    ValidationDomainError,
)
from app.domain.equipment_energy import POWER_FEATURES, EnergyProfile
from app.schemas.receipts import (
    ElectricityExpectationDTO,
    EquipmentContributionDTO,
    EquipmentMonthDTO,
    ReceiptDTO,
    ReceiptExpectationDTO,
    ReceiptForecastDTO,
    ReceiptPreviewDTO,
    ReceiptWriteDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import make_audit_record
from app.services.equipment_energy import calculate_month, make_revision, retire_for_replacement
from app.services.imports import MAX_IMPORT_BYTES
from app.services.receipt_forecast import compare_receipt, forecast_receipt, record_expectation
from app.services.receipt_preview import preview_receipt
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1")
ReadAuth = Annotated[
    AuthenticatedContext, Depends(require_permission(PermissionAction.RECEIPT_READ))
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


@router.post("/branches/{branch_id}/receipts/preview", operation_id="previewBranchReceipt")
def preview_branch_receipt(
    branch_id: UUID,
    auth: WriteAuth,
    _: Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)],
    clock: Annotated[Clock, Depends(get_clock)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    file: Annotated[UploadFile, File(...)],
    response: Response,
) -> ReceiptPreviewDTO:
    branch = own_branch(auth, branch_id)
    response.headers["Cache-Control"] = "private, no-store"
    return preview_receipt(
        file.filename or "", file.file.read(MAX_IMPORT_BYTES + 1),
        branch, auth.snapshot, clock.now(), settings,
    )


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


def energy_overview(
    month: str,
    equipment: tuple[EquipmentRecord, ...],
    passport: dict,
) -> EquipmentMonthDTO:
    change, items = calculate_month(equipment, month)
    power = {}
    for key in POWER_FEATURES:
        original = passport.get(key)
        power[key] = (
            format_decimal_up_to_6(Decimal(original) + change.get(key, Decimal(0)))
            if original not in (None, "")
            else None
        )
    curtain = power["curtain_power_kw"]
    return EquipmentMonthDTO(
        month=month,
        equipment_kwh=format_decimal_up_to_6(sum((kwh for _, kwh in items), Decimal(0))),
        power_kw=power,
        power_change_kw={key: format_decimal_up_to_6(value) for key, value in change.items()},
        curtain_installed=None if curtain is None else Decimal(curtain) > 0,
        led_share_needs_review=(
            bool(change.get("lighting_kw"))
            or any(kwh and item.energy_history[0].feature == "lighting_kw" for item, kwh in items)
        ),
        equipment=[
            EquipmentContributionDTO(id=item.id, name=item.name, kwh=format_decimal_up_to_6(kwh))
            for item, kwh in items
        ],
    )


@router.post("/branches/{branch_id}/equipment-preview", operation_id="previewEquipmentMonth")
def preview_equipment_month(
    branch_id: UUID,
    month: MonthQuery,
    equipment_type_id: UUID,
    profile: EnergyProfile,
    auth: Annotated[
        AuthenticatedContext, Depends(require_permission(PermissionAction.ENERGY_EQUIPMENT_WRITE))
    ],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
    replaces_equipment_id: UUID | None = None,
) -> EquipmentMonthDTO:
    branch = own_branch(auth, branch_id)
    parse_month_ym(month)
    now = clock.now()
    eq_type = next(
        (
            item
            for item in auth.snapshot.equipment_types
            if item.id == equipment_type_id and item.active and item.archived_at is None
        ),
        None,
    )
    if eq_type is None:
        raise NotFoundError("NOT_FOUND", "Тип оборудования недоступен.")
    revision = make_revision(profile, eq_type.code, branch, None, auth.user.id, now)
    equipment = tuple(item for item in auth.snapshot.equipment if item.branch_id == branch.id)
    if replaces_equipment_id is not None:
        predecessor = next((item for item in equipment if item.id == replaces_equipment_id), None)
        if predecessor is None:
            raise NotFoundError("NOT_FOUND", "Заменяемый прибор недоступен в этом ОПС.")
        if profile.included_in_baseline:
            raise ValidationDomainError(
                "INVALID_REPLACEMENT", "Отметьте заменяющий прибор как новый."
            )
        retired = retire_for_replacement(predecessor, profile.effective_on, auth.user.id, now)
        equipment = tuple(retired if item.id == retired.id else item for item in equipment)
    draft = EquipmentRecord(
        UUID(int=0),
        1,
        now,
        now,
        None,
        branch.id,
        "Новый прибор",
        eq_type.id,
        None,
        profile.effective_on,
        (revision,),
    )
    archive = uow.dataset_base.branch_view(branch.id) if uow.dataset_base else None
    return energy_overview(month, (*equipment, draft), (archive or {}).get("passport", {}))


@router.get(
    "/branches/{branch_id}/electricity-expectation", operation_id="getElectricityExpectation"
)
def electricity_expectation(
    branch_id: UUID,
    month: MonthQuery,
    auth: ReadAuth,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> ElectricityExpectationDTO:
    branch = own_branch(auth, branch_id)
    parse_month_ym(month)
    response.headers["Cache-Control"] = "private, no-store"
    archive = (uow.dataset_base.branch_view(branch.id) if uow.dataset_base else None) or {}
    equipment = tuple(item for item in auth.snapshot.equipment if item.branch_id == branch.id)
    overview = energy_overview(month, equipment, archive.get("passport", {}))
    result = ElectricityExpectationDTO(**overview.model_dump())
    resource = next(
        (
            item
            for item in auth.snapshot.resource_types
            if item.analytic_kind is AnalyticKind.ELECTRICITY
            and item.active
            and item.archived_at is None
        ),
        None,
    )
    if resource is None:
        return result.model_copy(update={"reason": "features_unavailable"})
    now = clock.now()
    archived = archive.get("months", {}).get(month, {}).get("electricity", {}).get("forecast")
    comparison = compare_receipt(
        settings,
        uow.dataset_base,
        auth,
        branch,
        resource,
        month,
        now,
        archived,
        Decimal(overview.equipment_kwh),
    )
    fields = comparison.model_dump(exclude={"month", "unit", "deviation_quantity"})
    result = result.model_copy(update={**fields, "deviation_kwh": comparison.deviation_quantity})
    if result.is_frozen or result.source is None or result.source == "peer_median":
        return result
    assert settings.state_file is not None
    as_of = now.astimezone(resolve_timezone(branch.timezone)).date().isoformat()
    calculated_on = record_expectation(
        settings.state_file, branch.id, result, as_of,
        ops_dsn=settings.ops_database_dsn.get_secret_value()
        if settings.storage_backend == "postgres" else None,
    )
    return result.model_copy(update={"calculated_on": calculated_on})


@router.get("/branches/{branch_id}/receipt-expectation", operation_id="getReceiptExpectation")
def receipt_expectation(
    branch_id: UUID,
    resource_type_id: UUID,
    month: MonthQuery,
    auth: ReadAuth,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> ReceiptExpectationDTO:
    branch = own_branch(auth, branch_id)
    resource = active_resource(auth.snapshot, resource_type_id)
    parse_month_ym(month)
    response.headers["Cache-Control"] = "private, no-store"
    archive = (uow.dataset_base.branch_view(branch.id) if uow.dataset_base else None) or {}
    archived = (
        archive.get("months", {})
        .get(month, {})
        .get(resource.analytic_kind.value, {})
        .get("forecast")
    )
    return compare_receipt(
        settings,
        uow.dataset_base,
        auth,
        branch,
        resource,
        month,
        clock.now(),
        archived,
    )
