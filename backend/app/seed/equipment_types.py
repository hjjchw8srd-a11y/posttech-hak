from datetime import datetime
from uuid import UUID

from app.domain.access_scope import AccessScope
from app.domain.common import EquipmentTypeRecord, RoleCode, RoleRecord
from app.domain.repository import UnitOfWork
from app.seed.config import deterministic_uuid

EQUIPMENT_TYPE_PRESETS = (
    ("lighting", "Осветительная установка"),
    ("meter_panel", "Вводно-распределительный щит"),
    ("boiler", "Котёл отопления"),
    ("pump", "Циркуляционный насос"),
    ("electrical_appliance", "Электроприбор"),
    ("computer", "Компьютер и монитор"),
    ("printer", "Принтер и МФУ"),
    ("air_conditioner", "Кондиционер"),
    ("electric_heater", "Электрообогреватель"),
    ("air_curtain", "Тепловая завеса"),
    ("ventilation", "Вентиляционная установка"),
    ("water_heater", "Водонагреватель"),
    ("refrigerator", "Холодильное оборудование"),
    ("terminal", "Терминал и экран"),
    ("building_envelope", "Ограждающая конструкция и входная группа"),
    ("heating_control", "Арматура и автоматика отопления"),
    ("plumbing", "Сантехнический узел"),
)


def ensure_equipment_types(uow: UnitOfWork, now: datetime) -> None:
    snapshot = uow.read_snapshot()
    if {code for code, _ in EQUIPMENT_TYPE_PRESETS} <= {
        item.code for item in snapshot.equipment_types
    } and any(role.code == RoleCode.ENGINEER for role in snapshot.roles):
        return
    scope = AccessScope(
        UUID(int=0), RoleCode.NETWORK_OWNER, 0, True, frozenset(), frozenset(), None
    )
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        if not any(role.code == RoleCode.ENGINEER for role in snapshot.roles):
            tx.roles.add(
                RoleRecord(
                    deterministic_uuid("role", "engineer"),
                    1,
                    now,
                    now,
                    None,
                    RoleCode.ENGINEER,
                    "Инженер",
                ),
                scope,
            )
        existing = {item.code for item in snapshot.equipment_types}
        for code, name in EQUIPMENT_TYPE_PRESETS:
            if code not in existing:
                tx.equipment_types.add(
                    EquipmentTypeRecord(
                        id=deterministic_uuid("equipment_type", code),
                        version=1,
                        created_at=now,
                        updated_at=now,
                        archived_at=None,
                        code=code,
                        name=name,
                        active=True,
                    ),
                    scope,
                )
        tx.commit()
