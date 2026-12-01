import argparse
import csv
import json
import os
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import file_digest
from io import TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from app.domain.calculations import round_money
from app.domain.clock import resolve_timezone
from app.domain.common import (
    BranchRecord,
    BranchTypeRecord,
    CustomFieldValueRecord,
    EquipmentRecord,
    HeatingKind,
    MeterRecord,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    RegionRecord,
    ScheduleItem,
    SettlementRecord,
    TariffRecord,
    VisitorRecord,
)
from app.seed.config import DEFAULT_TIMEZONE, deterministic_uuid
from app.seed.dataset_peers import PEER_GROUP_SIZE, PEER_SEED, build_dataset_peers
from app.seed.generator import build_seed_snapshot
from app.storage.codec import decode_snapshot_bytes, snapshot_to_dict
from app.storage.dataset_base import (
    DATASET_ARCHIVE_NAME,
    DATASET_COLLECTIONS,
    DATASET_PEER_COLLECTIONS,
    DATASET_SEED_VERSION,
    DatasetBase,
)
from app.storage.json_uow import JsonUnitOfWork, acquire_file_lock, load_and_validate_snapshot
from app.storage.validator import validate_snapshot

SOURCE_NAME = "energy_v2_network_gas_personnel"
PUBLIC_NAME = "heat-operations-v2-network-public.zip"
PUBLIC_PREFIX = "data/synthetic/energy_v2_network/public/"
RESOURCES = ("heat", "electricity", "water", "gas", "personnel")
LABELS = {
    "heat": "Тепло",
    "electricity": "Электричество",
    "water": "Вода",
    "gas": "Газ",
    "personnel": "Персонал",
}
SCHEDULE = {
    "daily_8_20": (7, "08:00", "20:00"),
    "mon_sat_8_20": (6, "08:00", "20:00"),
    "mon_fri_9_18": (5, "09:00", "18:00"),
    "rural_5d_short": (5, "09:00", "15:00"),
    "rural_3d_week": (3, "09:00", "14:00"),
}
THERMOSTAT_KEY = "has_smart_thermostat"
THERMOSTAT_LABEL = "Погодозависимый регулятор отопления"
HEATING = {
    "central_water": HeatingKind.CENTRAL,
    "own_boiler_gas": HeatingKind.GAS,
    "electric_only": HeatingKind.ELECTRIC,
    "own_boiler_solid_fuel": HeatingKind.OTHER,
}
TZ = resolve_timezone(DEFAULT_TIMEZONE)


def month_boundary(day: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=TZ).astimezone(UTC)


def csv_rows(archive, table):
    with TextIOWrapper(
        archive.open(f"{PUBLIC_PREFIX}{table}.csv"), encoding="utf-8", newline=""
    ) as stream:
        yield from csv.DictReader(stream)


def dataset_custom_values(branches, definitions, raw_branches, start):
    fields = {item.key: item.id for item in definitions}
    return tuple(
        CustomFieldValueRecord(
            deterministic_uuid("dataset_custom_value", f"{branch.id}:{key}"),
            1,
            start,
            start,
            None,
            fields[key],
            branch.id,
            value,
        )
        for branch in branches
        if branch.dataset_code in raw_branches
        for key, value in (
            (THERMOSTAT_KEY, raw_branches[branch.dataset_code]["weather_control"] == "True"),
            ("led_share_pct", raw_branches[branch.dataset_code]["led_share_pct"]),
        )
    )


def forecast_views(root, facts, coverage, before_month=None):
    for resource in RESOURCES:
        folder = (
            f"{SOURCE_NAME}_training"
            if resource in ("gas", "personnel")
            else "energy_v2_network_training"
        )
        path = root / folder / "forecast_ml" / f"{resource}_test.csv"
        target_column = "personnel_cost_rub" if resource == "personnel" else "target_consumption"
        seen = set()
        with path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                bid, month = row["branch_id"], row["month"][:7]
                if before_month is not None and month >= before_month:
                    continue
                key = bid, month
                value = facts[bid][month][resource]
                number = Decimal(row["forecast"])
                if (
                    key in seen
                    or row["unit"].lower() != value["unit"].lower()
                    or Decimal(row[target_column]) != Decimal(value["actual"])
                    or not number.is_finite()
                    or number < 0
                ):
                    raise ValueError(f"Несовместимый прогноз {resource} {key}")
                seen.add(key)
                value["forecast"] = str(number)
                value["forecast_source"] = "2.1" if resource in ("gas", "personnel") else "2.0"
        coverage[resource] = len(seen)


def build_dataset(root: Path, *, before_month: str | None = None) -> tuple:
    source = root / SOURCE_NAME
    with (source / PUBLIC_NAME).open("rb") as handle:
        digest = file_digest(handle, "sha256").hexdigest()
    checksums = dict(
        line.split()[::-1] for line in (source / "SHA256SUMS").read_text().splitlines()
    )
    if digest != checksums[PUBLIC_NAME]:
        raise ValueError("Хеш публичного архива расходится с SHA256SUMS.")
    with (source / "branch_id_crosswalk.csv").open(encoding="utf-8", newline="") as stream:
        crosswalk = {}
        for row in csv.DictReader(stream):
            key = row["new_branch_id"]
            if key in crosswalk or row["new_zip_sha256"] != digest:
                raise ValueError(f"Несовместимая запись справочника UUID {key}")
            crosswalk[key] = UUID(row["new_app_uuid"])
    seed, _ = build_seed_snapshot()
    network = seed.networks[0]
    facts = defaultdict(lambda: defaultdict(dict))
    passports = defaultdict(list)
    rounding = []
    with ZipFile(source / PUBLIC_NAME) as archive:
        expected = json.loads(archive.read("manifest.json"))
        if expected["schema_version"] != "2.1-network" or not expected["synthetic"]:
            raise ValueError("Ожидается синтетический архив сети 2.1.")
        start = month_boundary(expected["period"][0])
        base = 1, start, start, None
        locations = {r["location_id"]: r for r in csv_rows(archive, "locations")}
        regions = {}
        settlements = {}
        for code, row in locations.items():
            reg = row["region_code"]
            regions.setdefault(
                reg,
                RegionRecord(
                    deterministic_uuid("dataset_region", reg),
                    *base,
                    row["region_name"],
                    reg,
                    row["climate_profile"],
                ),
            )
            settlements[code] = SettlementRecord(
                deterministic_uuid("dataset_location", code),
                *base,
                regions[reg].id,
                row["settlement_name"],
                code,
            )
        raw_branches = {r["branch_id"]: r for r in csv_rows(archive, "branches")}
        if (
            set(raw_branches) != set(crosswalk)
            or len(raw_branches) != expected["rows"]["branches"]
            or len(set(crosswalk.values())) != len(crosswalk)
        ):
            raise ValueError("Справочник UUID не совпадает с реестром исходной поставки.")
        kinds = {
            code: BranchTypeRecord(
                deterministic_uuid("dataset_type", code), *base, code, label, True
            )
            for code, label in {
                "warehouse": "Склад",
                "urban_main": "Крупное городское ОПС",
                "urban_standard": "Городское ОПС",
                "urban_compact": "Компактное городское ОПС",
                "district_hub": "Районный узел",
                "rural_standard": "Сельское ОПС",
                "rural_small": "Малое сельское ОПС",
            }.items()
        }
        branches = []
        for bid, row in sorted(raw_branches.items()):
            count, opens, closes = SCHEDULE[row["weekly_schedule"]]
            hours = count * (int(closes[:2]) - int(opens[:2]))
            branches.append(
                BranchRecord(
                    crosswalk[bid],
                    *base,
                    str(900000 + int(bid.split("-")[1])),
                    settlements[row["location_id"]].id,
                    kinds[row["object_type"]].id,
                    row["synthetic_address"],
                    Decimal(row["total_area_m2"]),
                    int(row["building_floors"]),
                    Decimal(hours),
                    DEFAULT_TIMEZONE,
                    tuple(ScheduleItem(day, opens, closes) for day in range(1, count + 1)),
                    (),
                    HEATING[row["heating_type"]],
                    (),
                    network.id,
                    bid,
                )
            )
        types = {item.analytic_kind: item.id for item in seed.resource_types}
        meter_ids = {}
        meters = []
        for row in csv_rows(archive, "meters"):
            key = row["meter_id"]
            mid = deterministic_uuid("dataset_meter", key)
            meter_ids[key] = mid
            meters.append(
                MeterRecord(
                    mid,
                    *base,
                    crosswalk[row["branch_id"]],
                    types[row["resource"]],
                    key,
                    Decimal(1),
                    start,
                    None,
                    Decimal(row["initial_value"]),
                    None,
                    None,
                )
            )
        readings = tuple(
            ReadingRecord(
                deterministic_uuid("dataset_reading", r["reading_id"]),
                *base,
                meter_ids[r["meter_id"]],
                month_boundary(r["reading_date"]),
                Decimal(r["reading_value"]),
                ReadingSource.SEED,
                ReadingQuality.ACTUAL,
            )
            for r in csv_rows(archive, "readings")
            if before_month is None or r["reading_date"] <= f"{before_month}-01"
        )
        if (
            (before_month is None and len(readings) != expected["rows"]["readings"])
            or len(meter_ids) != expected["rows"]["meters"]
        ):
            raise ValueError("Количество счётчиков или показаний расходится с манифестом.")
        contracts = {r["contract_id"]: r for r in csv_rows(archive, "contracts")}
        tariffs = []
        for row in csv_rows(archive, "tariffs"):
            contract = contracts[row["contract_id"]]
            tariffs.append(
                TariffRecord(
                    deterministic_uuid("dataset_tariff", row["tariff_id"]),
                    *base,
                    crosswalk[contract["branch_id"]],
                    types[contract["resource"]],
                    month_boundary(row["valid_from"]),
                    month_boundary(row["valid_to"]),
                    Decimal(row["variable_tariff_rub_per_unit"]),
                    "RUB",
                    Decimal(row["fixed_part_rub_per_month"]),
                )
            )
        visitors = tuple(
            VisitorRecord(
                deterministic_uuid("dataset_visit", f"{r['branch_id']}:{r['month']}"),
                *base,
                crosswalk[r["branch_id"]],
                r["month"][:7],
                int(r["visitors"]),
            )
            for r in csv_rows(archive, "heat_operation_hours")
            if before_month is None or r["month"][:7] < before_month
        )
        equipment_type = next(item for item in seed.equipment_types if item.code == "boiler")
        equipment = tuple(
            EquipmentRecord(
                deterministic_uuid("dataset_boiler", r["boiler_id"]),
                *base,
                crosswalk[r["branch_id"]],
                "Котёл",
                equipment_type.id,
                r["boiler_id"],
                None,
            )
            for r in csv_rows(archive, "boilers")
        )
        for r in csv_rows(archive, "resource_intervals"):
            bid, month, resource = r["branch_id"], r["start_date"][:7], r["resource"]
            if before_month is not None and month >= before_month:
                continue
            facts[bid][month][resource] = {
                "unit": r["unit"],
                "actual": r["quantity"],
                "cost_rub": r["cost_rub"],
            }
            qty, rate, fee, published = (
                r[k]
                for k in (
                    "quantity",
                    "variable_tariff_rub_per_unit",
                    "fixed_part_rub_per_month",
                    "cost_rub",
                )
            )
            if round_money(Decimal(qty) * Decimal(rate) + Decimal(fee)) != Decimal(published):
                rounding.append(
                    (str(crosswalk[bid]), str(types[resource]), month, qty, rate, fee, published)
                )
        for r in csv_rows(archive, "personnel_payroll"):
            if before_month is not None and r["month"][:7] >= before_month:
                continue
            facts[r["branch_id"]][r["month"][:7]]["personnel"] = {
                "unit": "RUB",
                "actual": r["personnel_cost_rub"],
                "cost_rub": r["personnel_cost_rub"],
            }
        for row in csv_rows(archive, "passport_history"):
            passports[row["branch_id"]].append(row)
    coverage = {}
    forecast_views(root, facts, coverage, before_month)
    users = tuple(
        replace(user, branch_ids=(crosswalk["OPS-0304"],)) if user.role_code == "employee" else user
        for user in seed.users
    )
    overlay = replace(
        seed,
        seed_version=DATASET_SEED_VERSION,
        generated_at=start,
        branches=tuple(branches),
        users=users,
        regions=tuple(regions.values()),
        settlements=tuple(settlements.values()),
        branch_types=tuple(kinds.values()),
        equipment=equipment,
        meters=tuple(meters),
        meter_readings=(),
        tariffs=(),
        visitor_statistics=(),
        maintenance_tasks=(),
        maintenance_logs=(),
        custom_field_definitions=tuple(
            replace(definition, label=THERMOSTAT_LABEL)
            if definition.key == THERMOSTAT_KEY
            else definition
            for definition in seed.custom_field_definitions
        ),
        custom_field_values=dataset_custom_values(
            branches,
            seed.custom_field_definitions,
            raw_branches,
            start,
        ),
    )
    snapshot = replace(
        overlay, meter_readings=readings, tariffs=tuple(tariffs), visitor_statistics=visitors
    )
    validate_snapshot(snapshot)
    manifest = {
        "version": DATASET_SEED_VERSION,
        "source_schema": expected["schema_version"],
        "source_sha256": digest,
        "branches": len(branches),
        "forecast_rows": coverage,
        "branch_codes": {str(uid): code for code, uid in crosswalk.items()},
    }
    if before_month is not None:
        manifest["holdout_month"] = before_month
    return (
        overlay,
        snapshot,
        manifest,
        rounding,
        {
            str(crosswalk[bid]): {
                "branch_code": bid,
                "passport": raw_branches[bid],
                "passport_history": passports[bid],
                "months": data,
            }
            for bid, data in facts.items()
        },
    )


def initialize(root: Path, state_file: Path, *, before_month: str | None = None) -> bool:
    index = state_file.with_name(DATASET_ARCHIVE_NAME)
    upgrading = state_file.exists()
    if before_month is not None and (upgrading or index.exists()):
        raise FileExistsError("Для отложенного месяца нужен новый каталог данных.")
    if upgrading:
        existing = decode_snapshot_bytes(state_file.read_bytes())
        if existing.seed_version != DATASET_SEED_VERSION:
            raise ValueError("Сначала выполните явное переключение проверенного снимка 2.1.")
        if not index.is_file():
            raise ValueError("Для снимка 2.1 отсутствует индекс датасета.")
        with ZipFile(index) as archive:
            previous_manifest = json.loads(archive.read("manifest.json"))
        if "synthetic_peers" in previous_manifest:
            return False
    overlay, snapshot, manifest, rounding, views = build_dataset(root, before_month=before_month)
    if upgrading and previous_manifest["source_sha256"] != manifest["source_sha256"]:
        raise ValueError("Обновление аналогов требует ту же исходную поставку 2.1.")
    peers, peer_views = build_dataset_peers(snapshot, views)
    manifest["branches"] += len(peers.branches)
    manifest["branch_codes"].update({str(row.id): row.dataset_code for row in peers.branches})
    manifest["synthetic_peers"] = {
        "count": len(peers.branches),
        "seed": PEER_SEED,
        "minimum_network_group_size": PEER_GROUP_SIZE,
    }
    state_file.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=state_file.parent) as staging:
        staged = Path(staging)
        bundle = staged / index.name
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("cost-rounding.json", json.dumps(rounding))
            collections = snapshot_to_dict(snapshot)["collections"]
            peer_collections = snapshot_to_dict(peers)["collections"]
            for name in DATASET_COLLECTIONS | DATASET_PEER_COLLECTIONS:
                original_rows = collections[name] if name in DATASET_COLLECTIONS else []
                archive.writestr(
                    f"{name}.json",
                    json.dumps(
                        original_rows + peer_collections[name],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                )
            for bid, view in (views | peer_views).items():
                archive.writestr(
                    f"branches/{bid}.json",
                    json.dumps(view, ensure_ascii=False, separators=(",", ":")),
                )
        del collections, peer_collections, snapshot, peers, views, peer_views
        dataset = DatasetBase(bundle)
        if upgrading:
            with acquire_file_lock(state_file, exclusive=True):
                with ZipFile(index) as archive:
                    current_manifest = json.loads(archive.read("manifest.json"))
                if current_manifest != previous_manifest:
                    raise ValueError("Индекс поставки изменился во время подготовки аналогов.")
                load_and_validate_snapshot(state_file, dataset)
                os.replace(bundle, index)
        else:
            staged_state = staged / state_file.name
            JsonUnitOfWork(staged_state).write_initial_snapshot(overlay)
            load_and_validate_snapshot(staged_state, dataset)
            if state_file.exists() or index.exists():
                raise FileExistsError("Каталог поставки уже занят.")
            os.replace(bundle, index)
            os.replace(staged_state, state_file)
    print(json.dumps({key: value for key, value in manifest.items() if key != "branch_codes"}))
    return True


def main():
    parser = argparse.ArgumentParser(description="Подготовка снимка ОПС и индекса поставки 2.1")
    parser.add_argument("--synthetic-dir", type=Path, default=Path("data/synthetic"))
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    initialize(args.synthetic_dir, args.data_dir / "demo-state.json")


if __name__ == "__main__":
    main()
