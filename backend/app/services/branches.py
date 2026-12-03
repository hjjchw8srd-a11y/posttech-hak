from dataclasses import replace
from datetime import datetime
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_branch_access,
    authorize_role_action,
    resolve_scoped_branch_ids,
)
from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.branch_ownership import branch_creator_id
from app.domain.common import (
    BranchRecord,
    ConflictError,
    CustomFieldEntityType,
    EquipmentRecord,
    ForbiddenError,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    ScheduleItem,
    StaleVersionError,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork
from app.schemas.branches import (
    BranchCreateDTO,
    BranchDTO,
    BranchOptionDTO,
    BranchPatchDTO,
    BranchResponsibilityDTO,
    EquipmentCreateDTO,
    EquipmentDTO,
    EquipmentPatchDTO,
    RegionDTO,
    ResponsibleUserDTO,
    SettlementDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    ListPage,
    MutationOutcome,
    apply_search_sort_paginate,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)
from app.services.custom_fields import (
    apply_custom_values_in_tx,
    assert_required_custom_fields_present,
)
from app.services.equipment_energy import make_revision, retire_for_replacement

REGION_SORT_WHITELIST = {"name": lambda item: item.name.lower()}
SETTLEMENT_SORT_WHITELIST = {"name": lambda item: item.name.lower()}
BRANCH_SORT_WHITELIST = {
    "updated_at": lambda item: item.updated_at,
    "postal_code": lambda item: item.postal_code,
    "address": lambda item: item.address.lower(),
    "area_m2": lambda item: item.area_m2,
}
EQUIPMENT_SORT_WHITELIST = {"name": lambda item: item.name.lower()}


class BranchesService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_regions(
        self,
        auth: AuthenticatedContext,
        *,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[RegionDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_READ)
        snapshot = auth.snapshot
        items = [
            item
            for item in snapshot.regions
            if item.archived_at is None
            and (auth.scope.network_id is not None or auth.scope.allows_region_id(item.id))
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.name, item.code, item.climate_zone),
            sort=sort,
            sort_whitelist=REGION_SORT_WHITELIST,
            default_sort="name",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=RegionDTO.from_record,
        )

    def list_settlements(
        self,
        auth: AuthenticatedContext,
        *,
        region_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[SettlementDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_READ)
        snapshot = auth.snapshot
        if region_id is not None:
            region_exists = any(
                item.id == region_id and item.archived_at is None for item in snapshot.regions
            )
            if not region_exists or (
                auth.scope.network_id is None and not auth.scope.allows_region_id(region_id)
            ):
                raise NotFoundError("NOT_FOUND", "Регион не найден или недоступен.")

        items = [
            item
            for item in snapshot.settlements
            if item.archived_at is None
            and (auth.scope.network_id is not None or auth.scope.allows_region_id(item.region_id))
            and (region_id is None or item.region_id == region_id)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.name, item.code),
            sort=sort,
            sort_whitelist=SETTLEMENT_SORT_WHITELIST,
            default_sort="name",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=SettlementDTO.from_record,
        )

    def list_branch_options(self, auth: AuthenticatedContext) -> list[BranchOptionDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_READ)
        branches = sorted(
            (
                branch for branch in auth.snapshot.branches
                if branch.archived_at is None and auth.scope.allows_branch_id(branch.id)
            ),
            key=lambda branch: (branch.postal_code, branch.id),
        )
        return [BranchOptionDTO.from_record(branch) for branch in branches]

    def list_branches(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[BranchDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_READ)
        snapshot = auth.snapshot
        scope = auth.scope
        if scope.network_id is not None:
            scope = replace(
                scope, allowed_region_ids=frozenset(item.id for item in snapshot.regions)
            )
        scoped_ids = resolve_scoped_branch_ids(
            scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        items = [
            item for item in snapshot.branches if item.archived_at is None and item.id in scoped_ids
        ]
        settlements_by_id = {item.id: item for item in snapshot.settlements}
        regions_by_id = {item.id: item for item in snapshot.regions}
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                item.dataset_code or "",
                item.postal_code,
                item.address,
                settlements_by_id[item.settlement_id].name,
                regions_by_id[settlements_by_id[item.settlement_id].region_id].name,
            ),
            sort=sort,
            sort_whitelist=BRANCH_SORT_WHITELIST,
            default_sort="postal_code",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=lambda record: BranchDTO.from_record(
                record, created_by_user_id=branch_creator_id(snapshot, record)
            ),
        )

    def get_branch(self, auth: AuthenticatedContext, branch_id: UUID) -> BranchDTO:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_READ)
        authorize_branch_access(auth.scope, branch_id)
        branch = next(
            (
                item
                for item in auth.snapshot.branches
                if item.id == branch_id and item.archived_at is None
            ),
            None,
        )
        if branch is None:
            raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
        return BranchDTO.from_record(
            branch, created_by_user_id=branch_creator_id(auth.snapshot, branch)
        )

    def create_branch(
        self,
        auth: AuthenticatedContext,
        payload: BranchCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[BranchDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = BranchDTO.model_validate(dict(existing_idemp.response))
                record = tx.branches.get(dto.id, auth.scope, include_archived=True)
                if record is None:
                    raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
                dto = dto.model_copy(
                    update={"created_by_user_id": branch_creator_id(tx.snapshot(), record)}
                )
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            settlement = next(
                (
                    item
                    for item in snap.settlements
                    if item.id == payload.settlement_id and item.archived_at is None
                ),
                None,
            )
            if settlement is None or auth.scope.network_id is None:
                raise NotFoundError("NOT_FOUND", "Населённый пункт не найден или недоступен.")

            branch_type = next(
                (item for item in snap.branch_types if item.id == payload.branch_type_id),
                None,
            )
            if branch_type is None:
                raise NotFoundError("NOT_FOUND", "Тип отделения не найден.")
            if branch_type.archived_at is not None or not branch_type.active:
                raise ConflictError(
                    "CATALOG_INACTIVE",
                    "Нельзя создать отделение с архивным или отключённым типом.",
                )

            if any(
                item.archived_at is None and item.postal_code == payload.postal_code
                for item in snap.branches
            ):
                raise ConflictError(
                    "DUPLICATE_POSTAL_CODE",
                    "Отделение с таким почтовым индексом уже существует.",
                )

            branch_id = uuid4()
            responsible_ids = self._validate_responsible_users(
                snap,
                payload.responsible_user_ids,
                branch_id=branch_id,
                network_id=auth.scope.network_id,
            )
            schedule = tuple(
                ScheduleItem(weekday=item.weekday, open=item.open, close=item.close)
                for item in payload.schedule
            )
            record = BranchRecord(
                id=branch_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                postal_code=payload.postal_code,
                settlement_id=payload.settlement_id,
                branch_type_id=payload.branch_type_id,
                address=payload.address,
                area_m2=payload.area_m2,
                heated_area_m2=payload.heated_area_m2,
                placement_type=payload.placement_type,
                floors=payload.floors,
                weekly_open_hours=payload.weekly_open_hours,
                timezone=payload.timezone,
                schedule=schedule,
                responsible_user_ids=responsible_ids,
                heating_kind=payload.heating_kind,
                photo_ids=(),
                network_id=auth.scope.network_id,
                created_by_user_id=auth.user.id,
            )
            tx.branches.add(record, auth.scope)
            tx_scope = (
                auth.scope
                if auth.scope.is_global
                else replace(
                    auth.scope,
                    allowed_branch_ids=auth.scope.allowed_branch_ids | {branch_id},
                )
            )
            if payload.custom_values:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.BRANCH,
                    entity_id=branch_id,
                    values=payload.custom_values,
                    scope=tx_scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.BRANCH,
                entity_id=branch_id,
            )

            dto = BranchDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="branch.create",
                    entity_type="branch",
                    entity_id=record.id,
                    before=None,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=record.version)

    def update_branch(
        self,
        auth: AuthenticatedContext,
        branch_id: UUID,
        payload: BranchPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[BranchDTO]:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.branches.get(branch_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия отделения устарела.")

            snap = tx.snapshot()
            fields_set = payload.model_fields_set

            new_settlement_id = (
                payload.settlement_id
                if "settlement_id" in fields_set and payload.settlement_id is not None
                else existing.settlement_id
            )
            new_branch_type_id = (
                payload.branch_type_id
                if "branch_type_id" in fields_set and payload.branch_type_id is not None
                else existing.branch_type_id
            )
            new_area_m2 = (
                payload.area_m2
                if "area_m2" in fields_set and payload.area_m2 is not None
                else existing.area_m2
            )
            new_weekly_open_hours = (
                payload.weekly_open_hours
                if "weekly_open_hours" in fields_set and payload.weekly_open_hours is not None
                else existing.weekly_open_hours
            )
            new_heating_kind = (
                payload.heating_kind
                if "heating_kind" in fields_set and payload.heating_kind is not None
                else existing.heating_kind
            )
            new_timezone = (
                payload.timezone
                if "timezone" in fields_set and payload.timezone is not None
                else existing.timezone
            )

            if "settlement_id" in fields_set and new_settlement_id != existing.settlement_id:
                new_settlement = next(
                    (
                        item
                        for item in snap.settlements
                        if item.id == new_settlement_id and item.archived_at is None
                    ),
                    None,
                )
                if new_settlement is None:
                    raise NotFoundError(
                        "NOT_FOUND", "Целевой населённый пункт не найден или недоступен."
                    )

            dimension_changed = (
                new_area_m2 != existing.area_m2
                or new_weekly_open_hours != existing.weekly_open_hours
                or new_branch_type_id != existing.branch_type_id
                or new_heating_kind != existing.heating_kind
                or new_settlement_id != existing.settlement_id
                or new_timezone != existing.timezone
            )
            if dimension_changed and self._branch_has_readings(snap, branch_id):
                raise ConflictError(
                    "HISTORICAL_DIMENSION_LOCKED",
                    "Нельзя менять исторические характеристики отделения "
                    "после появления показаний.",
                )

            if "branch_type_id" in fields_set and new_branch_type_id != existing.branch_type_id:
                new_branch_type = next(
                    (item for item in snap.branch_types if item.id == new_branch_type_id),
                    None,
                )
                if new_branch_type is None:
                    raise NotFoundError("NOT_FOUND", "Тип отделения не найден.")
                if new_branch_type.archived_at is not None or not new_branch_type.active:
                    raise ConflictError(
                        "CATALOG_INACTIVE",
                        "Нельзя назначить архивный или отключённый тип отделения.",
                    )

            new_postal_code = (
                payload.postal_code
                if "postal_code" in fields_set and payload.postal_code is not None
                else existing.postal_code
            )
            if new_postal_code != existing.postal_code and any(
                item.id != branch_id
                and item.archived_at is None
                and item.postal_code == new_postal_code
                for item in snap.branches
            ):
                raise ConflictError(
                    "DUPLICATE_POSTAL_CODE",
                    "Отделение с таким почтовым индексом уже существует.",
                )

            new_responsible = (
                self._validate_responsible_users(
                    snap,
                    payload.responsible_user_ids or [],
                    branch_id=branch_id,
                    network_id=existing.network_id,
                    allow_multiple=tuple(dict.fromkeys(payload.responsible_user_ids or []))
                    == existing.responsible_user_ids,
                )
                if "responsible_user_ids" in fields_set
                else self._validate_responsible_users(
                    snap,
                    list(existing.responsible_user_ids),
                    branch_id=branch_id,
                    network_id=existing.network_id,
                    allow_multiple=True,
                )
            )
            new_schedule = (
                tuple(
                    ScheduleItem(weekday=item.weekday, open=item.open, close=item.close)
                    for item in (payload.schedule or [])
                )
                if "schedule" in fields_set
                else existing.schedule
            )

            before_dict = BranchDTO.from_record(existing).model_dump(mode="json")
            heated_area = (
                payload.heated_area_m2
                if "heated_area_m2" in fields_set
                else existing.heated_area_m2
            )
            if heated_area is not None and heated_area > new_area_m2:
                raise ValidationDomainError(
                    "INVALID_HEATED_AREA", "Отапливаемая площадь не может превышать общую."
                )
            candidate = replace(
                existing,
                created_by_user_id=branch_creator_id(snap, existing),
                postal_code=new_postal_code,
                settlement_id=new_settlement_id,
                branch_type_id=new_branch_type_id,
                address=payload.address if "address" in fields_set else existing.address,
                area_m2=new_area_m2,
                heated_area_m2=heated_area,
                placement_type=(
                    payload.placement_type
                    if "placement_type" in fields_set
                    else existing.placement_type
                ),
                floors=payload.floors if "floors" in fields_set else existing.floors,
                weekly_open_hours=new_weekly_open_hours,
                timezone=new_timezone,
                schedule=new_schedule,
                responsible_user_ids=new_responsible,
                heating_kind=new_heating_kind,
                updated_at=now,
            )
            updated = tx.branches.update(candidate, auth.scope, expected_version=expected_version)

            if "custom_values" in fields_set and payload.custom_values is not None:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.BRANCH,
                    entity_id=branch_id,
                    values=payload.custom_values,
                    scope=auth.scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.BRANCH,
                entity_id=branch_id,
            )

            dto = BranchDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="branch.update",
                    entity_type="branch",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def get_responsibility(
        self, auth: AuthenticatedContext, branch_id: UUID
    ) -> BranchResponsibilityDTO:
        branch = self.get_branch(auth, branch_id)
        users = {user.id: user for user in auth.snapshot.users}
        current = [
            ResponsibleUserDTO(
                id=user.id,
                display_name=user.display_name,
                active=user.active and user.archived_at is None,
            )
            for uid in branch.responsible_user_ids
            if (user := users.get(uid)) is not None
        ]
        candidates = []
        if auth.user.role_code == RoleCode.NETWORK_OWNER:
            candidates = [
                ResponsibleUserDTO(id=user.id, display_name=user.display_name, active=True)
                for user in users.values()
                if user.active
                and user.archived_at is None
                and build_access_scope(user, auth.snapshot).allows_branch_id(branch_id)
            ]
        candidates.sort(key=lambda user: (user.display_name.casefold(), str(user.id)))
        return BranchResponsibilityDTO(current=current, candidates=candidates)

    def archive_branch(
        self,
        auth: AuthenticatedContext,
        branch_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.BRANCH_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.branches.get(branch_id, auth.scope, include_archived=True)
            if existing is None or not auth.scope.allows_branch_id(branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
            snap = tx.snapshot()
            if branch_creator_id(snap, existing) != auth.user.id:
                raise ForbiddenError(
                    "BRANCH_DELETE_NOT_CREATOR", "Удалить можно только ОПС, которое вы добавили."
                )
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия отделения устарела.")

            if any(
                meter.branch_id == branch_id
                and meter.archived_at is None
                and meter.retired_at is None
                for meter in snap.meters
            ):
                raise ConflictError(
                    "BRANCH_HAS_ACTIVE_METERS",
                    "Нельзя архивировать отделение с действующими приборами учёта.",
                )
            if any(
                task.branch_id == branch_id
                and task.archived_at is None
                and task.status in (TaskStatus.PLANNED, TaskStatus.IN_PROGRESS)
                for task in snap.maintenance_tasks
            ):
                raise ConflictError(
                    "BRANCH_HAS_ACTIVE_TASKS",
                    "Нельзя архивировать отделение с незавершёнными работами.",
                )
            if any(
                item.branch_id == branch_id
                and item.archived_at is None
                and item.data.get("status") != "rejected"
                and item.data.get("work_status") != "completed"
                for item in snap.service_requests
            ):
                raise ConflictError(
                    "BRANCH_HAS_OPEN_REQUESTS", "Сначала закройте заявки отделения."
                )

            before_dict = BranchDTO.from_record(existing).model_dump(mode="json")
            archived = tx.branches.archive(
                branch_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = BranchDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="branch.archive",
                    entity_type="branch",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def list_equipment(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[EquipmentDTO]:
        authorize_role_action(auth.scope, PermissionAction.EQUIPMENT_READ)
        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        items = [
            item
            for item in snapshot.equipment
            if item.archived_at is None and item.branch_id in scoped_ids
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.name, item.serial_number),
            sort=sort,
            sort_whitelist=EQUIPMENT_SORT_WHITELIST,
            default_sort="name",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=EquipmentDTO.from_record,
        )

    def get_equipment(self, auth: AuthenticatedContext, equipment_id: UUID) -> EquipmentDTO:
        authorize_role_action(auth.scope, PermissionAction.EQUIPMENT_READ)
        eq = next(
            (
                item
                for item in auth.snapshot.equipment
                if item.id == equipment_id and item.archived_at is None
            ),
            None,
        )
        if eq is None or not auth.scope.allows_branch_id(eq.branch_id):
            raise NotFoundError("NOT_FOUND", "Оборудование не найдено или недоступно.")
        return EquipmentDTO.from_record(eq)

    def create_equipment(
        self,
        auth: AuthenticatedContext,
        payload: EquipmentCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[EquipmentDTO]:
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            scope = self._equipment_write_scope(auth, snap)
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = EquipmentDTO.model_validate(dict(existing_idemp.response))
                if not scope.allows_branch_id(dto.branch_id):
                    raise NotFoundError("NOT_FOUND", "Оборудование не найдено или недоступно.")
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            branch = tx.branches.get(payload.branch_id, scope, include_archived=False)
            if branch is None or not scope.allows_branch_id(payload.branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            eq_type = next(
                (item for item in snap.equipment_types if item.id == payload.equipment_type_id),
                None,
            )
            if eq_type is None:
                raise NotFoundError("NOT_FOUND", "Тип оборудования не найден.")
            if eq_type.archived_at is not None or not eq_type.active:
                raise ConflictError(
                    "CATALOG_INACTIVE",
                    "Нельзя создать оборудование с архивным или отключённым типом.",
                )

            energy_history = ()
            if payload.energy is not None:
                authorize_role_action(scope, PermissionAction.ENERGY_EQUIPMENT_WRITE)
                if payload.installed_on not in (None, payload.energy.effective_on):
                    raise ValidationDomainError(
                        "INVALID_DATE", "Дата установки должна совпадать с датой ввода."
                    )
                energy_history = (
                    make_revision(
                        payload.energy,
                        eq_type.code,
                        branch,
                        payload.serial_number,
                        auth.user.id,
                        now,
                    ),
                )
            elif scope.role_code == RoleCode.ENGINEER or payload.replaces_equipment_id:
                raise ValidationDomainError(
                    "ENERGY_REQUIRED", "Укажите энергетические параметры прибора."
                )

            if payload.replaces_equipment_id is not None:
                old = tx.equipment.get(payload.replaces_equipment_id, scope, include_archived=False)
                if old is None or old.branch_id != branch.id:
                    raise NotFoundError("NOT_FOUND", "Заменяемый прибор недоступен в этом ОПС.")
                profile = energy_history[0].profile
                if profile.included_in_baseline:
                    raise ValidationDomainError(
                        "INVALID_REPLACEMENT", "Отметьте заменяющий прибор как новый."
                    )
                retired = tx.equipment.update(
                    retire_for_replacement(old, profile.effective_on, auth.user.id, now),
                    scope,
                    expected_version=old.version,
                )
                tx.append_audit(
                    make_audit_record(
                        actor_id=auth.user.id,
                        action="equipment.retire",
                        entity_type="equipment",
                        entity_id=old.id,
                        before=EquipmentDTO.from_record(old).model_dump(mode="json"),
                        after=EquipmentDTO.from_record(retired).model_dump(mode="json"),
                        request_id=request_id,
                        now=now,
                    )
                )

            eq_id = uuid4()
            record = EquipmentRecord(
                id=eq_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                branch_id=payload.branch_id,
                name=payload.name,
                equipment_type_id=payload.equipment_type_id,
                serial_number=payload.serial_number,
                installed_on=payload.energy.effective_on
                if payload.energy
                else payload.installed_on,
                energy_history=energy_history,
                replaces_equipment_id=payload.replaces_equipment_id,
            )
            tx.equipment.add(record, scope)
            if payload.custom_values:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.EQUIPMENT,
                    entity_id=eq_id,
                    values=payload.custom_values,
                    scope=scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.EQUIPMENT,
                entity_id=eq_id,
            )

            dto = EquipmentDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="equipment.create",
                    entity_type="equipment",
                    entity_id=record.id,
                    before=None,
                    after=serialized,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=record.version)

    def update_equipment(
        self,
        auth: AuthenticatedContext,
        equipment_id: UUID,
        payload: EquipmentPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[EquipmentDTO]:

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            scope = self._equipment_write_scope(auth, snap)
            existing = tx.equipment.get(equipment_id, scope, include_archived=False)
            if existing is None or not scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Оборудование не найдено или недоступно.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия оборудования устарела.")

            fields_set = payload.model_fields_set

            new_type_id = (
                payload.equipment_type_id
                if "equipment_type_id" in fields_set and payload.equipment_type_id is not None
                else existing.equipment_type_id
            )
            if "equipment_type_id" in fields_set and new_type_id != existing.equipment_type_id:
                if any(
                    meter.equipment_id == equipment_id and meter.archived_at is None
                    for meter in snap.meters
                ):
                    raise ConflictError(
                        "EQUIPMENT_IN_USE",
                        "Нельзя изменить тип оборудования, связанного с прибором учёта.",
                    )
                eq_type = next(
                    (item for item in snap.equipment_types if item.id == new_type_id),
                    None,
                )
                if eq_type is None:
                    raise NotFoundError("NOT_FOUND", "Тип оборудования не найден.")
                if eq_type.archived_at is not None or not eq_type.active:
                    raise ConflictError(
                        "CATALOG_INACTIVE",
                        "Нельзя назначить архивный или отключённый тип оборудования.",
                    )

            energy_history = existing.energy_history
            serial = (
                payload.serial_number if "serial_number" in fields_set else existing.serial_number
            )
            installed_on = (
                payload.installed_on if "installed_on" in fields_set else existing.installed_on
            )
            if energy_history or payload.energy is not None or scope.role_code == RoleCode.ENGINEER:
                authorize_role_action(scope, PermissionAction.ENERGY_EQUIPMENT_WRITE)
                if energy_history and (
                    new_type_id != existing.equipment_type_id
                    or installed_on != existing.installed_on
                ):
                    raise ValidationDomainError(
                        "ENERGY_HISTORY", "Тип и дата ввода зафиксированы историей."
                    )
                if payload.energy is not None:
                    profile = payload.energy
                    branch = tx.branches.get(existing.branch_id, scope, include_archived=False)
                    if branch is None:
                        raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
                    if energy_history and (
                        profile.effective_on < energy_history[0].profile.effective_on
                        or profile.included_in_baseline
                        != energy_history[0].profile.included_in_baseline
                    ):
                        raise ValidationDomainError(
                            "ENERGY_HISTORY",
                            "Дата изменения и включение в исходную мощность противоречат истории.",
                        )
                    if any(item.replaces_equipment_id == existing.id for item in snap.equipment):
                        raise ValidationDomainError("ENERGY_HISTORY", "Прибор уже заменён.")
                    type_code = next(
                        item.code for item in snap.equipment_types if item.id == new_type_id
                    )
                    revision = make_revision(profile, type_code, branch, serial, auth.user.id, now)
                    if (
                        not energy_history
                        or revision.profile != energy_history[-1].profile
                        or (revision.hours_by_weekday != energy_history[-1].hours_by_weekday)
                    ):
                        energy_history = (*energy_history, revision)
                    installed_on = installed_on or profile.effective_on
                elif not energy_history:
                    raise ValidationDomainError(
                        "ENERGY_REQUIRED", "Укажите энергетические параметры прибора."
                    )
                if serial and any(item.profile.quantity != 1 for item in energy_history):
                    raise ValidationDomainError(
                        "INVALID_QUANTITY", "Серийный номер относится к одной единице."
                    )

            before_dict = EquipmentDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                name=payload.name if "name" in fields_set else existing.name,
                equipment_type_id=new_type_id,
                serial_number=serial,
                installed_on=installed_on,
                energy_history=energy_history,
                updated_at=now,
            )
            updated = tx.equipment.update(candidate, scope, expected_version=expected_version)
            if "custom_values" in fields_set and payload.custom_values is not None:
                apply_custom_values_in_tx(
                    tx,
                    entity_type=CustomFieldEntityType.EQUIPMENT,
                    entity_id=equipment_id,
                    values=payload.custom_values,
                    scope=scope,
                    now=now,
                )
            assert_required_custom_fields_present(
                tx,
                entity_type=CustomFieldEntityType.EQUIPMENT,
                entity_id=equipment_id,
            )

            dto = EquipmentDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="equipment.update",
                    entity_type="equipment",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_equipment(
        self,
        auth: AuthenticatedContext,
        equipment_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            scope = self._equipment_write_scope(auth, snap)
            existing = tx.equipment.get(equipment_id, scope, include_archived=True)
            if existing is None or not scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Оборудование не найдено или недоступно.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия оборудования устарела.")

            if existing.energy_history or scope.role_code == RoleCode.ENGINEER:
                raise ConflictError(
                    "ENERGY_HISTORY", "Для электроприбора укажите дату вывода из эксплуатации."
                )

            if any(
                meter.equipment_id == equipment_id
                and meter.archived_at is None
                and meter.retired_at is None
                for meter in snap.meters
            ):
                raise ConflictError(
                    "EQUIPMENT_IN_USE",
                    "Нельзя архивировать оборудование, связанное с действующим прибором учёта.",
                )

            before_dict = EquipmentDTO.from_record(existing).model_dump(mode="json")
            archived = tx.equipment.archive(
                equipment_id,
                scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = EquipmentDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="equipment.archive",
                    entity_type="equipment",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    @staticmethod
    def _equipment_write_scope(auth: AuthenticatedContext, snapshot: ReadSnapshot) -> AccessScope:
        user = next(
            (
                user
                for user in snapshot.users
                if user.id == auth.user.id and user.active and user.archived_at is None
            ),
            None,
        )
        if user is None or user.version != auth.user.version:
            raise ForbiddenError("FORBIDDEN", "Права изменились. Войдите снова.")
        scope = build_access_scope(user, snapshot)
        authorize_role_action(scope, PermissionAction.EQUIPMENT_WRITE)
        return scope

    @staticmethod
    def _branch_has_readings(snapshot: ReadSnapshot, branch_id: UUID) -> bool:
        meter_ids = {meter.id for meter in snapshot.meters if meter.branch_id == branch_id}
        if not meter_ids:
            return False
        return any(
            reading.archived_at is None and reading.meter_id in meter_ids
            for reading in snapshot.meter_readings
        )

    @staticmethod
    def _validate_responsible_users(
        snapshot: ReadSnapshot,
        user_ids: list[UUID],
        *,
        branch_id: UUID,
        network_id: UUID | None,
        allow_multiple: bool = False,
    ) -> tuple[UUID, ...]:
        deduped = tuple(dict.fromkeys(user_ids))
        if len(deduped) > 1 and not allow_multiple:
            raise ValidationDomainError(
                "MULTIPLE_RESPONSIBLE_USERS", "У отделения может быть только один ответственный."
            )
        users_by_id = {user.id: user for user in snapshot.users}
        for uid in deduped:
            user = users_by_id.get(uid)
            if user is None or user.archived_at is not None or not user.active:
                raise ValidationDomainError(
                    "INVALID_RESPONSIBLE_USER",
                    "Ответственный пользователь не найден или отключён.",
                )
            if not (
                user.primary_branch_id == branch_id
                or (
                    user.role_code == RoleCode.NETWORK_OWNER
                    and network_id is not None
                    and user.network_id == network_id
                )
            ):
                raise ValidationDomainError(
                    "USER_OUT_OF_SCOPE", "Ответственный не входит в область отделения."
                )
        return deduped
