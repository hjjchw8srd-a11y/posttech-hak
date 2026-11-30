from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from app.domain.access import (
    PermissionAction,
    authorize_branch_access,
    authorize_role_action,
    resolve_scoped_branch_ids,
)
from app.domain.calculations import month_period_bounds_utc, parse_month_ym
from app.domain.common import (
    ConflictError,
    MeterRecord,
    NotFoundError,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    StaleVersionError,
    TariffRecord,
    ValidationDomainError,
    VisitorRecord,
)
from app.domain.repository import UnitOfWork
from app.schemas.resources import (
    MeterCreateDTO,
    MeterDTO,
    MeterPatchDTO,
    ReadingCreateDTO,
    ReadingDTO,
    ReadingPatchDTO,
    TariffCreateDTO,
    TariffDTO,
    TariffPatchDTO,
    VisitorCreateDTO,
    VisitorDTO,
    VisitorPatchDTO,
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

METER_SORT_WHITELIST = {"serial_number": lambda item: (item.serial_number or "").lower()}
READING_SORT_WHITELIST = {"measured_at": lambda item: item.measured_at}
TARIFF_SORT_WHITELIST = {"valid_from": lambda item: item.valid_from}
VISITOR_SORT_WHITELIST = {"month": lambda item: item.month}


class ResourcesService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def list_meters(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        meter_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[MeterDTO]:
        authorize_role_action(auth.scope, PermissionAction.METER_READ)
        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        res_filter_ids = self._resolve_resource_filter_ids(snapshot, resource_id)
        if meter_id is not None:
            self._assert_meter_in_scope(snapshot, auth, meter_id)

        rt_by_id = {rt.id: rt for rt in snapshot.resource_types}
        items = [
            item
            for item in snapshot.meters
            if item.archived_at is None
            and item.branch_id in scoped_ids
            and (res_filter_ids is None or item.resource_type_id in res_filter_ids)
            and (meter_id is None or item.id == meter_id)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                item.serial_number,
                rt_by_id[item.resource_type_id].code if item.resource_type_id in rt_by_id else None,
                rt_by_id[item.resource_type_id].name if item.resource_type_id in rt_by_id else None,
            ),
            sort=sort,
            sort_whitelist=METER_SORT_WHITELIST,
            default_sort="serial_number",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=MeterDTO.from_record,
        )

    def get_meter(self, auth: AuthenticatedContext, meter_id: UUID) -> MeterDTO:
        authorize_role_action(auth.scope, PermissionAction.METER_READ)
        meter = next(
            (
                item
                for item in auth.snapshot.meters
                if item.id == meter_id and item.archived_at is None
            ),
            None,
        )
        if meter is None or not auth.scope.allows_branch_id(meter.branch_id):
            raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")
        return MeterDTO.from_record(meter)

    def create_meter(
        self,
        auth: AuthenticatedContext,
        payload: MeterCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[MeterDTO]:
        authorize_role_action(auth.scope, PermissionAction.METER_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = MeterDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            branch = tx.branches.get(payload.branch_id, auth.scope, include_archived=False)
            if branch is None or not auth.scope.allows_branch_id(payload.branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            res_type = next(
                (item for item in snap.resource_types if item.id == payload.resource_type_id),
                None,
            )
            if res_type is None:
                raise NotFoundError("NOT_FOUND", "Тип ресурса не найден.")
            if res_type.code == "work_services":
                raise ValidationDomainError("SERVICE_EXPENSE_RESOURCE", "Услуги учитываются по квитанции в карточке работы.")
            if res_type.archived_at is not None or not res_type.active:
                raise ConflictError(
                    "CATALOG_INACTIVE",
                    "Нельзя создать прибор с архивным или отключённым типом ресурса.",
                )

            if payload.retired_at is not None:
                if payload.retired_at < payload.installed_at:
                    raise ValidationDomainError(
                        "INVALID_METER_DATES",
                        "Дата вывода прибора не может быть раньше даты установки.",
                    )
                raise ConflictError(
                    "FINAL_READING_REQUIRED",
                    "Перед выводом прибора из эксплуатации необходимо внести финальное показание.",
                )

            if payload.equipment_id is not None:
                self._validate_meter_equipment(snap, auth, payload.branch_id, payload.equipment_id)

            if payload.replacement_of_id is not None:
                self._validate_replacement_target(
                    snap,
                    auth,
                    meter_id=None,
                    branch_id=payload.branch_id,
                    resource_type_id=payload.resource_type_id,
                    installed_at=payload.installed_at,
                    replacement_of_id=payload.replacement_of_id,
                )

            record = MeterRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                branch_id=payload.branch_id,
                resource_type_id=payload.resource_type_id,
                serial_number=payload.serial_number,
                multiplier=payload.multiplier,
                installed_at=payload.installed_at,
                retired_at=None,
                initial_value=payload.initial_value,
                replacement_of_id=payload.replacement_of_id,
                equipment_id=payload.equipment_id,
            )
            tx.meters.add(record, auth.scope)
            dto = MeterDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="meter.create",
                    entity_type="meter",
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

    def update_meter(
        self,
        auth: AuthenticatedContext,
        meter_id: UUID,
        payload: MeterPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[MeterDTO]:
        authorize_role_action(auth.scope, PermissionAction.METER_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.meters.get(meter_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия прибора учёта устарела.")

            snap = tx.snapshot()
            fields_set = payload.model_fields_set
            meter_readings = [
                r
                for r in snap.meter_readings
                if r.archived_at is None and r.meter_id == meter_id
            ]
            has_readings = bool(meter_readings)

            new_multiplier = (
                payload.multiplier
                if "multiplier" in fields_set and payload.multiplier is not None
                else existing.multiplier
            )
            new_installed_at = (
                payload.installed_at
                if "installed_at" in fields_set and payload.installed_at is not None
                else existing.installed_at
            )
            new_initial_value = (
                payload.initial_value
                if "initial_value" in fields_set and payload.initial_value is not None
                else existing.initial_value
            )
            new_replacement_of_id = (
                payload.replacement_of_id
                if "replacement_of_id" in fields_set
                else existing.replacement_of_id
            )
            new_retired_at = (
                payload.retired_at if "retired_at" in fields_set else existing.retired_at
            )
            new_equipment_id = (
                payload.equipment_id if "equipment_id" in fields_set else existing.equipment_id
            )
            new_serial_number = (
                payload.serial_number if "serial_number" in fields_set else existing.serial_number
            )

            if has_readings and (
                new_multiplier != existing.multiplier
                or new_initial_value != existing.initial_value
                or new_installed_at != existing.installed_at
                or new_replacement_of_id != existing.replacement_of_id
            ):
                raise ConflictError(
                    "METER_IN_USE",
                    "Нельзя менять множитель, начальное значение, дату установки "
                    "или связь замены после появления показаний.",
                )

            if new_equipment_id is not None and new_equipment_id != existing.equipment_id:
                self._validate_meter_equipment(snap, auth, existing.branch_id, new_equipment_id)

            if (
                new_replacement_of_id is not None
                and new_replacement_of_id != existing.replacement_of_id
            ):
                self._validate_replacement_target(
                    snap,
                    auth,
                    meter_id=meter_id,
                    branch_id=existing.branch_id,
                    resource_type_id=existing.resource_type_id,
                    installed_at=new_installed_at,
                    replacement_of_id=new_replacement_of_id,
                )

            if new_retired_at != existing.retired_at:
                has_replacement_child = any(
                    m.id != meter_id and m.archived_at is None and m.replacement_of_id == meter_id
                    for m in snap.meters
                )
                if has_replacement_child:
                    raise ConflictError(
                        "METER_REPLACED",
                        "Нельзя менять дату вывода прибора, на который ссылается новый прибор.",
                    )
                if new_retired_at is not None:
                    if new_retired_at < new_installed_at:
                        raise ValidationDomainError(
                            "INVALID_METER_DATES",
                            "Дата вывода прибора раньше даты установки.",
                        )
                    if any(r.measured_at > new_retired_at for r in meter_readings):
                        raise ConflictError(
                            "READINGS_AFTER_RETIRED_AT",
                            "Существуют показания после указанной даты вывода прибора.",
                        )
                    has_final_actual = any(
                        r.measured_at == new_retired_at and r.quality == ReadingQuality.ACTUAL
                        for r in meter_readings
                    )
                    if not has_final_actual:
                        raise ConflictError(
                            "FINAL_READING_REQUIRED",
                            "Для вывода прибора требуется фактическое показание "
                            "на дату retired_at.",
                        )

            before_dict = MeterDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                serial_number=new_serial_number,
                multiplier=new_multiplier,
                installed_at=new_installed_at,
                retired_at=new_retired_at,
                initial_value=new_initial_value,
                replacement_of_id=new_replacement_of_id,
                equipment_id=new_equipment_id,
                updated_at=now,
            )
            updated = tx.meters.update(candidate, auth.scope, expected_version=expected_version)
            dto = MeterDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="meter.update",
                    entity_type="meter",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_meter(
        self,
        auth: AuthenticatedContext,
        meter_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.METER_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.meters.get(meter_id, auth.scope, include_archived=True)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия прибора учёта устарела.")

            snap = tx.snapshot()
            if any(r.meter_id == meter_id and r.archived_at is None for r in snap.meter_readings):
                raise ConflictError(
                    "METER_HAS_READINGS",
                    "Нельзя архивировать прибор учёта с активными показаниями.",
                )
            if any(
                m.id != meter_id and m.archived_at is None and m.replacement_of_id == meter_id
                for m in snap.meters
            ):
                raise ConflictError(
                    "METER_REPLACED",
                    "Нельзя архивировать прибор учёта, используемый в цепочке замен.",
                )

            before_dict = MeterDTO.from_record(existing).model_dump(mode="json")
            archived = tx.meters.archive(
                meter_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = MeterDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="meter.archive",
                    entity_type="meter",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def list_readings(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        meter_id: UUID | None,
        month: str | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[ReadingDTO]:
        authorize_role_action(auth.scope, PermissionAction.READING_READ)
        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        res_filter_ids = self._resolve_resource_filter_ids(snapshot, resource_id)
        if meter_id is not None:
            self._assert_meter_in_scope(snapshot, auth, meter_id)
        if month is not None:
            parse_month_ym(month)

        meters_by_id = {m.id: m for m in snapshot.meters if m.archived_at is None}
        branches_by_id = {b.id: b for b in snapshot.branches if b.archived_at is None}
        bounds_by_branch: dict[UUID, tuple[datetime, datetime]] = {}
        if month is not None:
            for bid in scoped_ids:
                branch = branches_by_id.get(bid)
                if branch is not None:
                    bounds_by_branch[bid] = month_period_bounds_utc(month, branch.timezone)

        items: list[ReadingRecord] = []
        for reading in snapshot.meter_readings:
            if reading.archived_at is not None:
                continue
            meter = meters_by_id.get(reading.meter_id)
            if meter is None or meter.branch_id not in scoped_ids:
                continue
            if res_filter_ids is not None and meter.resource_type_id not in res_filter_ids:
                continue
            if meter_id is not None and meter.id != meter_id:
                continue
            if month is not None:
                bounds = bounds_by_branch.get(meter.branch_id)
                if bounds is None or not (bounds[0] <= reading.measured_at < bounds[1]):
                    continue
            items.append(reading)

        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                item.source.value,
                item.quality.value,
                str(item.value),
                (
                    meters_by_id[item.meter_id].serial_number
                    if item.meter_id in meters_by_id
                    else None
                ),
            ),
            sort=sort,
            sort_whitelist=READING_SORT_WHITELIST,
            default_sort="measured_at",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=ReadingDTO.from_record,
        )

    def get_reading(self, auth: AuthenticatedContext, reading_id: UUID) -> ReadingDTO:
        authorize_role_action(auth.scope, PermissionAction.READING_READ)
        snap = auth.snapshot
        reading = next(
            (
                item
                for item in snap.meter_readings
                if item.id == reading_id and item.archived_at is None
            ),
            None,
        )
        if reading is None:
            raise NotFoundError("NOT_FOUND", "Показание не найдено или недоступно.")
        meter = next(
            (m for m in snap.meters if m.id == reading.meter_id and m.archived_at is None),
            None,
        )
        if meter is None or not auth.scope.allows_branch_id(meter.branch_id):
            raise NotFoundError("NOT_FOUND", "Показание не найдено или недоступно.")
        return ReadingDTO.from_record(reading)

    def create_reading(
        self,
        auth: AuthenticatedContext,
        payload: ReadingCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[ReadingDTO]:
        authorize_role_action(auth.scope, PermissionAction.READING_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = ReadingDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            meter = tx.meters.get(payload.meter_id, auth.scope, include_archived=False)
            if meter is None or not auth.scope.allows_branch_id(meter.branch_id):
                raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")

            if payload.source != ReadingSource.MANUAL:
                raise ValidationDomainError(
                    "INVALID_READING_SOURCE",
                    "В ручном API допустим только source=manual.",
                )

            self._validate_reading_constraints(
                snap,
                meter=meter,
                reading_id=None,
                measured_at=payload.measured_at,
                value=payload.value,
            )

            record = ReadingRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                meter_id=payload.meter_id,
                measured_at=payload.measured_at,
                value=payload.value,
                source=ReadingSource.MANUAL,
                quality=payload.quality,
            )
            tx.meter_readings.add(record, auth.scope)
            dto = ReadingDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="reading.create",
                    entity_type="meter_reading",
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

    def update_reading(
        self,
        auth: AuthenticatedContext,
        reading_id: UUID,
        payload: ReadingPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[ReadingDTO]:
        authorize_role_action(auth.scope, PermissionAction.READING_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.meter_readings.get(reading_id, auth.scope, include_archived=False)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Показание не найдено или недоступно.")
            snap = tx.snapshot()
            meter = tx.meters.get(existing.meter_id, auth.scope, include_archived=False)
            if meter is None or not auth.scope.allows_branch_id(meter.branch_id):
                raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия показания устарела.")

            fields_set = payload.model_fields_set
            if "source" in fields_set and payload.source != ReadingSource.MANUAL:
                raise ValidationDomainError(
                    "INVALID_READING_SOURCE",
                    "В ручном API допустим только source=manual.",
                )

            new_measured_at = (
                payload.measured_at
                if "measured_at" in fields_set and payload.measured_at is not None
                else existing.measured_at
            )
            new_value = (
                payload.value
                if "value" in fields_set and payload.value is not None
                else existing.value
            )
            new_quality = (
                payload.quality
                if "quality" in fields_set and payload.quality is not None
                else existing.quality
            )
            new_source = (
                payload.source
                if "source" in fields_set and payload.source is not None
                else existing.source
            )

            if (
                meter.retired_at is not None
                and existing.measured_at == meter.retired_at
                and (new_measured_at != meter.retired_at or new_quality != ReadingQuality.ACTUAL)
            ):
                raise ConflictError(
                    "FINAL_READING_REQUIRED",
                    "Нельзя сместить или ослабить финальное показание выведенного прибора.",
                )

            self._validate_reading_constraints(
                snap,
                meter=meter,
                reading_id=reading_id,
                measured_at=new_measured_at,
                value=new_value,
            )

            before_dict = ReadingDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                measured_at=new_measured_at,
                value=new_value,
                source=new_source,
                quality=new_quality,
                updated_at=now,
            )
            updated = tx.meter_readings.update(
                candidate, auth.scope, expected_version=expected_version
            )
            dto = ReadingDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="reading.update",
                    entity_type="meter_reading",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_reading(
        self,
        auth: AuthenticatedContext,
        reading_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.READING_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.meter_readings.get(reading_id, auth.scope, include_archived=True)
            if existing is None:
                raise NotFoundError("NOT_FOUND", "Показание не найдено или недоступно.")
            meter = tx.meters.get(existing.meter_id, auth.scope, include_archived=True)
            if meter is None or not auth.scope.allows_branch_id(meter.branch_id):
                raise NotFoundError("NOT_FOUND", "Показание не найдено или недоступно.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия показания устарела.")
            if meter.retired_at is not None and existing.measured_at == meter.retired_at:
                raise ConflictError(
                    "FINAL_READING_REQUIRED",
                    "Нельзя архивировать финальное показание выведенного прибора.",
                )

            before_dict = ReadingDTO.from_record(existing).model_dump(mode="json")
            archived = tx.meter_readings.archive(
                reading_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = ReadingDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="reading.archive",
                    entity_type="meter_reading",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def list_tariffs(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        meter_id: UUID | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[TariffDTO]:
        authorize_role_action(auth.scope, PermissionAction.TARIFF_READ)
        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        res_filter_ids = self._resolve_resource_filter_ids(snapshot, resource_id)
        meter_pair: tuple[UUID, UUID] | None = None
        if meter_id is not None:
            target_meter = self._assert_meter_in_scope(snapshot, auth, meter_id)
            meter_pair = (target_meter.branch_id, target_meter.resource_type_id)

        rt_by_id = {rt.id: rt for rt in snapshot.resource_types}
        items = [
            item
            for item in snapshot.tariffs
            if item.archived_at is None
            and item.branch_id in scoped_ids
            and (res_filter_ids is None or item.resource_type_id in res_filter_ids)
            and (meter_pair is None or (item.branch_id, item.resource_type_id) == meter_pair)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (
                str(item.price_per_unit),
                item.currency,
                rt_by_id[item.resource_type_id].code if item.resource_type_id in rt_by_id else None,
                rt_by_id[item.resource_type_id].name if item.resource_type_id in rt_by_id else None,
            ),
            sort=sort,
            sort_whitelist=TARIFF_SORT_WHITELIST,
            default_sort="valid_from",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=TariffDTO.from_record,
        )

    def get_tariff(self, auth: AuthenticatedContext, tariff_id: UUID) -> TariffDTO:
        authorize_role_action(auth.scope, PermissionAction.TARIFF_READ)
        tariff = next(
            (
                item
                for item in auth.snapshot.tariffs
                if item.id == tariff_id and item.archived_at is None
            ),
            None,
        )
        if tariff is None or not auth.scope.allows_branch_id(tariff.branch_id):
            raise NotFoundError("NOT_FOUND", "Тариф не найден или недоступен.")
        return TariffDTO.from_record(tariff)

    def create_tariff(
        self,
        auth: AuthenticatedContext,
        payload: TariffCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[TariffDTO]:
        authorize_role_action(auth.scope, PermissionAction.TARIFF_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = TariffDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            branch = tx.branches.get(payload.branch_id, auth.scope, include_archived=False)
            if branch is None or not auth.scope.allows_branch_id(payload.branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            res_type = next(
                (item for item in snap.resource_types if item.id == payload.resource_type_id),
                None,
            )
            if res_type is None:
                raise NotFoundError("NOT_FOUND", "Тип ресурса не найден.")
            if res_type.code == "work_services":
                raise ValidationDomainError("SERVICE_EXPENSE_RESOURCE", "Услуги учитываются по квитанции в карточке работы.")
            if res_type.archived_at is not None or not res_type.active:
                raise ConflictError(
                    "CATALOG_INACTIVE",
                    "Нельзя создать тариф для архивного или отключённого ресурса.",
                )

            self._validate_tariff_interval(
                snap,
                tariff_id=None,
                branch_id=payload.branch_id,
                resource_type_id=payload.resource_type_id,
                valid_from=payload.valid_from,
                valid_to=payload.valid_to,
            )

            record = TariffRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                branch_id=payload.branch_id,
                resource_type_id=payload.resource_type_id,
                valid_from=payload.valid_from,
                valid_to=payload.valid_to,
                price_per_unit=payload.price_per_unit,
                currency=payload.currency,
            )
            tx.tariffs.add(record, auth.scope)
            dto = TariffDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="tariff.create",
                    entity_type="tariff",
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

    def update_tariff(
        self,
        auth: AuthenticatedContext,
        tariff_id: UUID,
        payload: TariffPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[TariffDTO]:
        authorize_role_action(auth.scope, PermissionAction.TARIFF_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.tariffs.get(tariff_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Тариф не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия тарифа устарела.")

            snap = tx.snapshot()
            fields_set = payload.model_fields_set
            new_valid_from = (
                payload.valid_from
                if "valid_from" in fields_set and payload.valid_from is not None
                else existing.valid_from
            )
            new_valid_to = (
                payload.valid_to if "valid_to" in fields_set else existing.valid_to
            )
            new_price = (
                payload.price_per_unit
                if "price_per_unit" in fields_set and payload.price_per_unit is not None
                else existing.price_per_unit
            )
            new_currency = (
                payload.currency
                if "currency" in fields_set and payload.currency is not None
                else existing.currency
            )

            self._validate_tariff_interval(
                snap,
                tariff_id=tariff_id,
                branch_id=existing.branch_id,
                resource_type_id=existing.resource_type_id,
                valid_from=new_valid_from,
                valid_to=new_valid_to,
            )

            before_dict = TariffDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                valid_from=new_valid_from,
                valid_to=new_valid_to,
                price_per_unit=new_price,
                currency=new_currency,
                updated_at=now,
            )
            updated = tx.tariffs.update(candidate, auth.scope, expected_version=expected_version)
            dto = TariffDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="tariff.update",
                    entity_type="tariff",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_tariff(
        self,
        auth: AuthenticatedContext,
        tariff_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.TARIFF_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.tariffs.get(tariff_id, auth.scope, include_archived=True)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Тариф не найден или недоступен.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия тарифа устарела.")

            before_dict = TariffDTO.from_record(existing).model_dump(mode="json")
            archived = tx.tariffs.archive(
                tariff_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = TariffDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="tariff.archive",
                    entity_type="tariff",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    def list_visitors(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        month: str | None,
        q: str | None,
        sort: str | None,
        limit: int,
        offset: int,
    ) -> ListPage[VisitorDTO]:
        authorize_role_action(auth.scope, PermissionAction.VISITOR_READ)
        snapshot = auth.snapshot
        scoped_ids = resolve_scoped_branch_ids(
            auth.scope,
            snapshot,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            include_archived=False,
        )
        if month is not None:
            parse_month_ym(month)
        items = [
            item
            for item in snapshot.visitor_statistics
            if item.archived_at is None
            and item.branch_id in scoped_ids
            and (month is None or item.month == month)
        ]
        return apply_search_sort_paginate(
            items,
            q=q,
            search_values_fn=lambda item: (item.month, str(item.visitors)),
            sort=sort,
            sort_whitelist=VISITOR_SORT_WHITELIST,
            default_sort="month",
            limit=limit,
            offset=offset,
            revision=snapshot.revision,
            to_dto=VisitorDTO.from_record,
        )

    def get_visitor(self, auth: AuthenticatedContext, visitor_id: UUID) -> VisitorDTO:
        authorize_role_action(auth.scope, PermissionAction.VISITOR_READ)
        visitor = next(
            (
                item
                for item in auth.snapshot.visitor_statistics
                if item.id == visitor_id and item.archived_at is None
            ),
            None,
        )
        if visitor is None or not auth.scope.allows_branch_id(visitor.branch_id):
            raise NotFoundError("NOT_FOUND", "Запись посещаемости не найдена или недоступна.")
        return VisitorDTO.from_record(visitor)

    def create_visitor(
        self,
        auth: AuthenticatedContext,
        payload: VisitorCreateDTO,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[VisitorDTO]:
        authorize_role_action(auth.scope, PermissionAction.VISITOR_WRITE)
        request_hash = hash_request_payload(payload.model_dump(mode="json"))

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = VisitorDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            snap = tx.snapshot()
            branch = tx.branches.get(payload.branch_id, auth.scope, include_archived=False)
            if branch is None or not auth.scope.allows_branch_id(payload.branch_id):
                raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

            if any(
                item.archived_at is None
                and item.branch_id == payload.branch_id
                and item.month == payload.month
                for item in snap.visitor_statistics
            ):
                raise ConflictError(
                    "DUPLICATE_VISITOR_MONTH",
                    "Посещаемость для этого отделения и месяца уже внесена.",
                )

            record = VisitorRecord(
                id=uuid4(),
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                branch_id=payload.branch_id,
                month=payload.month,
                visitors=payload.visitors,
            )
            tx.visitor_statistics.add(record, auth.scope)
            dto = VisitorDTO.from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="visitor.create",
                    entity_type="visitor_statistic",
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

    def update_visitor(
        self,
        auth: AuthenticatedContext,
        visitor_id: UUID,
        payload: VisitorPatchDTO,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[VisitorDTO]:
        authorize_role_action(auth.scope, PermissionAction.VISITOR_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.visitor_statistics.get(visitor_id, auth.scope, include_archived=False)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Запись посещаемости не найдена или недоступна.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия записи посещаемости устарела.")

            snap = tx.snapshot()
            fields_set = payload.model_fields_set
            new_month = (
                payload.month
                if "month" in fields_set and payload.month is not None
                else existing.month
            )
            new_visitors = (
                payload.visitors
                if "visitors" in fields_set and payload.visitors is not None
                else existing.visitors
            )

            if new_month != existing.month and any(
                item.id != visitor_id
                and item.archived_at is None
                and item.branch_id == existing.branch_id
                and item.month == new_month
                for item in snap.visitor_statistics
            ):
                raise ConflictError(
                    "DUPLICATE_VISITOR_MONTH",
                    "Посещаемость для этого отделения и месяца уже внесена.",
                )

            before_dict = VisitorDTO.from_record(existing).model_dump(mode="json")
            candidate = replace(
                existing,
                month=new_month,
                visitors=new_visitors,
                updated_at=now,
            )
            updated = tx.visitor_statistics.update(
                candidate, auth.scope, expected_version=expected_version
            )
            dto = VisitorDTO.from_record(updated)
            after_dict = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="visitor.update",
                    entity_type="visitor_statistic",
                    entity_id=updated.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=updated.version)

    def archive_visitor(
        self,
        auth: AuthenticatedContext,
        visitor_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.VISITOR_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.visitor_statistics.get(visitor_id, auth.scope, include_archived=True)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Запись посещаемости не найдена или недоступна.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия записи посещаемости устарела.")

            before_dict = VisitorDTO.from_record(existing).model_dump(mode="json")
            archived = tx.visitor_statistics.archive(
                visitor_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            after_dict = VisitorDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="visitor.archive",
                    entity_type="visitor_statistic",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()

    @staticmethod
    def _resolve_resource_filter_ids(
        snapshot: ReadSnapshot,
        resource_id: str | None,
    ) -> set[UUID] | None:
        if resource_id is None:
            return None
        trimmed = resource_id.strip()
        if not trimmed:
            return None
        return {
            rt.id
            for rt in snapshot.resource_types
            if str(rt.id) == trimmed or rt.code == trimmed
        }

    @staticmethod
    def _assert_meter_in_scope(
        snapshot: ReadSnapshot,
        auth: AuthenticatedContext,
        meter_id: UUID,
    ) -> MeterRecord:
        meter = next(
            (m for m in snapshot.meters if m.id == meter_id and m.archived_at is None),
            None,
        )
        if meter is None:
            raise NotFoundError("NOT_FOUND", "Прибор учёта не найден или недоступен.")
        authorize_branch_access(auth.scope, meter.branch_id)
        return meter

    @staticmethod
    def _validate_meter_equipment(
        snapshot: ReadSnapshot,
        auth: AuthenticatedContext,
        branch_id: UUID,
        equipment_id: UUID,
    ) -> None:
        eq = next(
            (
                item
                for item in snapshot.equipment
                if item.id == equipment_id and item.archived_at is None
            ),
            None,
        )
        if eq is None or not auth.scope.allows_branch_id(eq.branch_id):
            raise NotFoundError("NOT_FOUND", "Оборудование не найдено или недоступно.")
        if eq.branch_id != branch_id:
            raise ValidationDomainError(
                "FK_MISMATCH",
                "Оборудование принадлежит другому отделению.",
            )

    @staticmethod
    def _validate_replacement_target(
        snapshot: ReadSnapshot,
        auth: AuthenticatedContext,
        *,
        meter_id: UUID | None,
        branch_id: UUID,
        resource_type_id: UUID,
        installed_at: datetime,
        replacement_of_id: UUID,
    ) -> None:
        if meter_id is not None and replacement_of_id == meter_id:
            raise ValidationDomainError(
                "INVALID_REPLACEMENT_TARGET",
                "Прибор не может заменять сам себя.",
            )
        prev = next(
            (
                item
                for item in snapshot.meters
                if item.id == replacement_of_id and item.archived_at is None
            ),
            None,
        )
        if prev is None or not auth.scope.allows_branch_id(prev.branch_id):
            raise NotFoundError("NOT_FOUND", "Заменяемый прибор учёта не найден или недоступен.")
        if prev.branch_id != branch_id or prev.resource_type_id != resource_type_id:
            raise ValidationDomainError(
                "INVALID_REPLACEMENT_TARGET",
                "Заменяемый прибор должен относиться к тому же отделению и ресурсу.",
            )
        if prev.retired_at is None:
            raise ConflictError(
                "REPLACEMENT_TARGET_NOT_RETIRED",
                "Заменяемый прибор должен быть предварительно выведен из эксплуатации.",
            )
        if installed_at != prev.retired_at:
            raise ValidationDomainError(
                "INVALID_REPLACEMENT_TIMING",
                "Дата установки нового прибора должна совпадать с датой вывода заменяемого.",
            )
        if any(
            item.id != meter_id
            and item.archived_at is None
            and item.replacement_of_id == replacement_of_id
            for item in snapshot.meters
        ):
            raise ConflictError(
                "DUPLICATE_REPLACEMENT",
                "Для указанного прибора уже зарегистрирована замена.",
            )

    @staticmethod
    def _validate_reading_constraints(
        snapshot: ReadSnapshot,
        *,
        meter: MeterRecord,
        reading_id: UUID | None,
        measured_at: datetime,
        value: Decimal,
    ) -> None:
        if measured_at < meter.installed_at:
            raise ValidationDomainError(
                "READING_BEFORE_INSTALL",
                "Дата показания не может быть раньше установки прибора.",
            )
        if meter.retired_at is not None and measured_at > meter.retired_at:
            raise ValidationDomainError(
                "READING_AFTER_RETIRED",
                "Дата показания не может быть позже вывода прибора из эксплуатации.",
            )
        if value < meter.initial_value:
            raise ValidationDomainError(
                "READING_BELOW_INITIAL",
                "Показание не может быть меньше начального значения прибора.",
            )

        others = [
            item
            for item in snapshot.meter_readings
            if item.archived_at is None and item.meter_id == meter.id and item.id != reading_id
        ]
        if any(item.measured_at == measured_at for item in others):
            raise ConflictError(
                "DUPLICATE_READING",
                "Показание прибора на указанную дату и время уже существует.",
            )

        prev_reading = max(
            (item for item in others if item.measured_at < measured_at),
            key=lambda item: item.measured_at,
            default=None,
        )
        next_reading = min(
            (item for item in others if item.measured_at > measured_at),
            key=lambda item: item.measured_at,
            default=None,
        )
        if prev_reading is not None and value < prev_reading.value:
            raise ValidationDomainError(
                "READING_DECREASE",
                "Показание не может быть меньше предыдущего по времени значения.",
            )
        if next_reading is not None and value > next_reading.value:
            raise ValidationDomainError(
                "READING_DECREASE",
                "Показание не может превышать следующее по времени значение.",
            )

    @staticmethod
    def _validate_tariff_interval(
        snapshot: ReadSnapshot,
        *,
        tariff_id: UUID | None,
        branch_id: UUID,
        resource_type_id: UUID,
        valid_from: datetime,
        valid_to: datetime | None,
    ) -> None:
        if valid_to is not None and valid_to <= valid_from:
            raise ValidationDomainError(
                "INVALID_TARIFF_RANGE",
                "Окончание действия тарифа должно быть строго позже начала.",
            )
        for other in snapshot.tariffs:
            if (
                other.archived_at is not None
                or other.id == tariff_id
                or other.branch_id != branch_id
                or other.resource_type_id != resource_type_id
            ):
                continue
            overlaps = (other.valid_to is None or valid_from < other.valid_to) and (
                valid_to is None or other.valid_from < valid_to
            )
            if overlaps:
                raise ValidationDomainError(
                    "TARIFF_OVERLAP",
                    "Интервалы тарифов для одного отделения и ресурса не должны пересекаться.",
                )
