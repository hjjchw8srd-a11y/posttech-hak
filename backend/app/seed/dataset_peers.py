from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from random import Random

from app.domain.calculations import round_money
from app.domain.common import ReadSnapshot
from app.seed.config import deterministic_uuid
from app.services.recommendations import MIN_COHORT_GROUP_SIZE, MIN_PEERS, build_branch_cohort

PEER_SEED = 20261130
PEER_GROUP_SIZE = max(MIN_COHORT_GROUP_SIZE, MIN_PEERS + 1)
MIN_CONSUMPTION_PCT = 86
MAX_CONSUMPTION_PCT = 114


def build_dataset_peers(snapshot: ReadSnapshot, views: dict) -> tuple[ReadSnapshot, dict]:
    branch_types = {item.id: item for item in snapshot.branch_types}
    settlements = {item.id: item for item in snapshot.settlements}
    regions = {item.id: item for item in snapshot.regions}
    groups = defaultdict(list)
    for branch in sorted(snapshot.branches, key=lambda item: item.postal_code):
        cohort = build_branch_cohort(branch, branch_types, settlements, regions)
        if cohort is None:
            raise ValueError(f"Не заполнены признаки сравнения ОПС {branch.dataset_code}.")
        groups[(branch.network_id, cohort.comparison_key())].append(branch)

    meters_by_branch = defaultdict(list)
    equipment_by_branch = defaultdict(list)
    readings_by_meter = defaultdict(list)
    tariffs_by_branch = defaultdict(list)
    visitors_by_branch = defaultdict(list)
    fields_by_branch = defaultdict(list)
    for meter in snapshot.meters:
        meters_by_branch[meter.branch_id].append(meter)
    for equipment in snapshot.equipment:
        equipment_by_branch[equipment.branch_id].append(equipment)
    for reading in snapshot.meter_readings:
        readings_by_meter[reading.meter_id].append(reading)
    for tariff in snapshot.tariffs:
        tariffs_by_branch[tariff.branch_id].append(tariff)
    for visitor in snapshot.visitor_statistics:
        visitors_by_branch[visitor.branch_id].append(visitor)
    for field in snapshot.custom_field_values:
        fields_by_branch[field.entity_id].append(field)

    rng = Random(PEER_SEED)
    peer_branches, peer_meters, peer_equipment = [], [], []
    peer_readings, peer_tariffs, peer_visitors, peer_fields = [], [], [], []
    peer_views = {}

    for members in groups.values():
        for offset in range(PEER_GROUP_SIZE - len(members)):
            donor = members[offset % len(members)]
            serial = len(peer_branches) + 1
            code = f"OPS-P{serial:04d}"
            peer_id = deterministic_uuid("dataset_peer", code)
            address = f"{donor.address}, синтетический аналог {serial}"
            peer_branches.append(
                replace(
                    donor,
                    id=peer_id,
                    postal_code=str(970000 + serial),
                    address=address,
                    dataset_code=code,
                    photo_ids=(),
                    responsible_user_ids=(),
                )
            )
            factor = Decimal(rng.randint(MIN_CONSUMPTION_PCT, MAX_CONSUMPTION_PCT)) / 100

            equipment_ids = {}
            for item in equipment_by_branch[donor.id]:
                equipment_id = deterministic_uuid("dataset_peer_equipment", f"{code}:{item.id}")
                equipment_ids[item.id] = equipment_id
                peer_equipment.append(
                    replace(
                        item,
                        id=equipment_id,
                        branch_id=peer_id,
                        serial_number=f"{code}-{len(equipment_ids)}",
                    )
                )

            donor_meters = meters_by_branch[donor.id]
            meter_ids = {
                meter.id: deterministic_uuid("dataset_peer_meter", f"{code}:{meter.id}")
                for meter in donor_meters
            }
            for position, meter in enumerate(donor_meters, start=1):
                meter_id = meter_ids[meter.id]
                peer_meters.append(
                    replace(
                        meter,
                        id=meter_id,
                        branch_id=peer_id,
                        serial_number=f"M-{code}-{position}",
                        initial_value=meter.initial_value * factor,
                        replacement_of_id=meter_ids.get(meter.replacement_of_id),
                        equipment_id=equipment_ids.get(meter.equipment_id),
                    )
                )
                peer_readings.extend(
                    replace(
                        row,
                        id=deterministic_uuid("dataset_peer_reading", f"{code}:{row.id}"),
                        meter_id=meter_id,
                        value=row.value * factor,
                    )
                    for row in readings_by_meter[meter.id]
                )

            peer_tariffs.extend(
                replace(
                    row,
                    id=deterministic_uuid("dataset_peer_tariff", f"{code}:{row.id}"),
                    branch_id=peer_id,
                )
                for row in tariffs_by_branch[donor.id]
            )
            peer_visitors.extend(
                replace(
                    row,
                    id=deterministic_uuid("dataset_peer_visitor", f"{code}:{row.id}"),
                    branch_id=peer_id,
                    visitors=round(row.visitors * factor.sqrt()),
                )
                for row in visitors_by_branch[donor.id]
            )
            peer_fields.extend(
                replace(
                    row,
                    id=deterministic_uuid("dataset_peer_field", f"{code}:{row.id}"),
                    entity_id=peer_id,
                )
                for row in fields_by_branch[donor.id]
            )

            view = views[str(donor.id)]
            peer_views[str(peer_id)] = {
                "branch_code": code,
                "passport": view["passport"] | {"branch_id": code, "synthetic_address": address},
                "passport_history": [row | {"branch_id": code} for row in view["passport_history"]],
                "months": {
                    month: {
                        "personnel": {
                            "unit": "RUB",
                            "actual": str(cost),
                            "cost_rub": str(cost),
                        },
                    }
                    for month, resources in view["months"].items()
                    for cost in [round_money(Decimal(resources["personnel"]["actual"]) * factor)]
                },
            }

    return replace(
        snapshot,
        branches=tuple(peer_branches),
        meters=tuple(peer_meters),
        equipment=tuple(peer_equipment),
        meter_readings=tuple(peer_readings),
        tariffs=tuple(peer_tariffs),
        visitor_statistics=tuple(peer_visitors),
        custom_field_values=tuple(peer_fields),
    ), peer_views
