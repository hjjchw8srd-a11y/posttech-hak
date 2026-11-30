from calendar import monthrange
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from app.domain.common import BranchRecord, EquipmentRecord, ValidationDomainError
from app.domain.equipment_energy import ELECTRIC_TYPES, EnergyProfile, EnergyRevision


def make_revision(
    profile: EnergyProfile,
    type_code: str,
    branch: BranchRecord,
    serial: str | None,
    actor_id: UUID,
    now: datetime,
) -> EnergyRevision:
    feature = ELECTRIC_TYPES.get(type_code)
    if feature is None:
        raise ValidationDomainError("NOT_ELECTRIC_LOAD", "Выберите тип электрооборудования.")
    if serial and profile.quantity != 1:
        raise ValidationDomainError("INVALID_QUANTITY", "Серийный номер относится к одной единице.")
    hours = [Decimal(0)] * 7
    if profile.schedule_mode == "continuous":
        hours = [Decimal(24)] * 7
    elif profile.schedule_mode == "custom":
        for day in profile.weekdays:
            hours[day - 1] = profile.hours_per_day or Decimal(0)
    else:
        for slot in branch.schedule:
            start, end = time.fromisoformat(slot.open), time.fromisoformat(slot.close)
            minutes = (end.hour - start.hour) * 60 + end.minute - start.minute
            hours[slot.weekday - 1] += Decimal(minutes) / 60
        if not any(hours):
            raise ValidationDomainError("MISSING_SCHEDULE", "У ОПС отсутствует график работы.")
    return EnergyRevision(
        profile=profile,
        feature=feature,
        hours_by_weekday=tuple(hours),
        recorded_at=now,
        actor_id=actor_id,
    )


def active_revision(history: tuple[EnergyRevision, ...], day: date) -> EnergyRevision | None:
    active = None
    for revision in history:
        if revision.profile.effective_on <= day and (
            active is None or revision.profile.effective_on >= active.profile.effective_on
        ):
            active = revision
    return active


def retire_for_replacement(
    old: EquipmentRecord,
    start: date,
    actor_id: UUID,
    now: datetime,
) -> EquipmentRecord:
    active = active_revision(old.energy_history, start)
    if (
        active is None
        or not active.is_running(start)
        or any(revision.profile.effective_on > start for revision in old.energy_history)
    ):
        raise ValidationDomainError(
            "INVALID_REPLACEMENT",
            "У заменяемого прибора должен быть действующий профиль без будущих изменений.",
        )
    revision = active.model_copy(
        update={
            "profile": active.profile.model_copy(
                update={"effective_on": start, "retired_on": start}
            ),
            "actor_id": actor_id,
            "recorded_at": now,
        }
    )
    return replace(old, energy_history=(*old.energy_history, revision), updated_at=now)


def calculate_month(
    equipment: tuple[EquipmentRecord, ...],
    month: str,
) -> tuple[dict[str, Decimal], list[tuple[EquipmentRecord, Decimal]]]:
    first = date.fromisoformat(f"{month}-01")
    days = monthrange(first.year, first.month)[1]
    changes: dict[str, Decimal] = {}
    items = []
    for item in equipment:
        if not item.energy_history:
            continue
        first_profile = item.energy_history[0]
        energy = Decimal(0)
        used = False
        for offset in range(days):
            day = first + timedelta(days=offset)
            active = active_revision(item.energy_history, day)
            if active is None:
                continue
            baseline = first_profile if first_profile.profile.included_in_baseline else None
            usage = active.daily_kwh(day) if active.is_running(day) else Decimal(0)
            energy += usage - (baseline.daily_kwh(day) if baseline else 0)
            used = used or bool(usage) or (baseline is not None and bool(baseline.daily_kwh(day)))
            if offset == days - 1:
                power = active.profile.power_kw if active.is_running(day) else Decimal(0)
                changes[active.feature] = (
                    changes.get(active.feature, Decimal(0))
                    + power
                    - (baseline.profile.power_kw if baseline else 0)
                )
        if used:
            items.append((item, energy))
    return changes, items
