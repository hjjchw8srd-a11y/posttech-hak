import hashlib
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.domain.clock import parse_utc_datetime, resolve_timezone
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    BranchTypeRecord,
    ContractorRecord,
    CustomFieldEntityType,
    CustomFieldRecord,
    CustomFieldValueRecord,
    CustomFieldValueType,
    EquipmentRecord,
    EquipmentTypeRecord,
    HeatingKind,
    MaintenanceLogRecord,
    MaintenanceTypeRecord,
    MeterRecord,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    ResourceUnit,
    RoleCode,
    RoleRecord,
    ScheduleItem,
    SettlementRecord,
    TariffRecord,
    TaskRecord,
    TaskStatus,
    UserRecord,
    VisitorRecord,
)
from app.storage.codec import encode_snapshot_bytes
from legacy_seed.config import (
    DEFAULT_AS_OF_ISO,
    DEFAULT_SEED,
    DEFAULT_TIMEZONE,
    HEAT_SEASONAL_FACTORS,
    METHODOLOGY_VERSION,
    SEED_MONTHS,
    SEED_VERSION,
    deterministic_uuid,
)


@dataclass(frozen=True)
class SeedManifest:
    seed: int
    seed_version: int
    as_of: datetime
    snapshot_sha256: str
    scenario_ids: dict[str, str]
    counts: dict[str, int]


def month_boundaries_utc(timezone_name: str) -> list[datetime]:
    tz = resolve_timezone(timezone_name)
    points: list[datetime] = []
    for month in SEED_MONTHS:
        year_str, mon_str = month.split("-")
        local_dt = datetime(int(year_str), int(mon_str), 1, 0, 0, 0, tzinfo=tz)
        points.append(local_dt.astimezone(UTC))
    end_local = datetime(2026, 11, 1, 0, 0, 0, tzinfo=tz)
    points.append(end_local.astimezone(UTC))
    return points


def build_schedule(days: int) -> tuple[ScheduleItem, ...]:
    return tuple(
        ScheduleItem(weekday=day, open="09:00", close="17:00") for day in range(1, days + 1)
    )


def build_seed_snapshot(
    seed: int = DEFAULT_SEED,
    as_of: datetime | None = None,
) -> tuple[ReadSnapshot, SeedManifest]:
    clock_now = as_of if as_of is not None else parse_utc_datetime(DEFAULT_AS_OF_ISO)
    rng = random.Random(seed)
    tz = resolve_timezone(DEFAULT_TIMEZONE)
    boundaries = month_boundaries_utc(DEFAULT_TIMEZONE)
    mid_october_utc = datetime(2026, 10, 16, 0, 0, 0, tzinfo=tz).astimezone(UTC)

    roles = tuple(
        RoleRecord(
            id=deterministic_uuid("role", code.value),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code=code,
            name=name,
        )
        for code, name in (
            (RoleCode.EMPLOYEE, "Сотрудник отделения"),
            (RoleCode.MANAGER, "Руководитель сети"),
            (RoleCode.MAINTENANCE, "Служба эксплуатации"),
            (RoleCode.REGIONAL_MANAGER, "Региональный менеджер"),
            (RoleCode.ADMIN, "Администратор"),
        )
    )

    region_specs = (
        ("tver", "Тверская область", 170000),
        ("pskov", "Псковская область", 180000),
        ("smolensk", "Смоленская область", 214000),
        ("yaroslavl", "Ярославская область", 150000),
    )
    regions = tuple(
        RegionRecord(
            id=deterministic_uuid("region", code),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            name=name,
            code=code,
            climate_zone="C1",
        )
        for code, name, _ in region_specs
    )
    region_by_code = {item.code: item for item in regions}

    settlement_specs = (
        ("tver", "tver-city", "Тверь"),
        ("tver", "rzhev", "Ржев"),
        ("pskov", "pskov-city", "Псков"),
        ("pskov", "ostrov", "Остров"),
        ("smolensk", "smolensk-city", "Смоленск"),
        ("smolensk", "vyazma", "Вязьма"),
        ("yaroslavl", "yaroslavl-city", "Ярославль"),
        ("yaroslavl", "rybinsk", "Рыбинск"),
    )
    settlements = tuple(
        SettlementRecord(
            id=deterministic_uuid("settlement", f"{reg_code}:{city_code}"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            region_id=region_by_code[reg_code].id,
            name=city_name,
            code=city_code,
        )
        for reg_code, city_code, city_name in settlement_specs
    )
    settlement_by_code = {item.code: item for item in settlements}

    branch_types = (
        BranchTypeRecord(
            id=deterministic_uuid("branch_type", "urban"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="urban",
            name="Городское отделение",
            active=True,
        ),
        BranchTypeRecord(
            id=deterministic_uuid("branch_type", "rural"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="rural",
            name="Сельское отделение",
            active=True,
        ),
        BranchTypeRecord(
            id=deterministic_uuid("branch_type", "hub"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="hub",
            name="Укрупнённое отделение",
            active=True,
        ),
    )
    branch_type_by_code = {item.code: item for item in branch_types}

    equipment_types = tuple(
        EquipmentTypeRecord(
            id=deterministic_uuid("equipment_type", code),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code=code,
            name=name,
            active=True,
        )
        for code, name in (
            ("lighting", "Осветительная установка"),
            ("meter_panel", "Вводно-распределительный щит"),
            ("boiler", "Котёл отопления"),
            ("pump", "Циркуляционный насос"),
        )
    )
    eq_type_by_code = {item.code: item for item in equipment_types}

    resource_types = (
        ResourceTypeRecord(
            id=deterministic_uuid("resource_type", "electricity"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="electricity",
            name="Электроэнергия",
            unit=ResourceUnit.KWH,
            unit_label="кВт·ч",
            analytic_kind=AnalyticKind.ELECTRICITY,
            active=True,
        ),
        ResourceTypeRecord(
            id=deterministic_uuid("resource_type", "heat"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="heat",
            name="Тепловая энергия",
            unit=ResourceUnit.GCAL,
            unit_label="Гкал",
            analytic_kind=AnalyticKind.HEAT,
            active=True,
        ),
        ResourceTypeRecord(
            id=deterministic_uuid("resource_type", "water"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="water",
            name="Водоснабжение",
            unit=ResourceUnit.M3,
            unit_label="м³",
            analytic_kind=AnalyticKind.WATER,
            active=True,
        ),
        ResourceTypeRecord(
            id=deterministic_uuid("resource_type", "gas"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="gas",
            name="Природный газ",
            unit=ResourceUnit.M3,
            unit_label="м³",
            analytic_kind=AnalyticKind.GAS,
            active=True,
        ),
        ResourceTypeRecord(
            id=deterministic_uuid("resource_type", "solid_fuel"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="solid_fuel",
            name="Твёрдое топливо (демо-ресурс)",
            unit=ResourceUnit.CUSTOM,
            unit_label="т",
            analytic_kind=AnalyticKind.CUSTOM,
            active=True,
        ),
    )
    res_by_code = {item.code: item for item in resource_types}

    maintenance_types = (
        MaintenanceTypeRecord(
            id=deterministic_uuid("maintenance_type", "cleaning"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="cleaning",
            name="Плановая уборка",
            active=True,
            default_interval_days=30,
        ),
        MaintenanceTypeRecord(
            id=deterministic_uuid("maintenance_type", "inspection"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="inspection",
            name="Осмотр инженерных систем",
            active=True,
            default_interval_days=90,
        ),
        MaintenanceTypeRecord(
            id=deterministic_uuid("maintenance_type", "meter_verification"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="meter_verification",
            name="Поверка прибора учёта",
            active=True,
            default_interval_days=365,
        ),
        MaintenanceTypeRecord(
            id=deterministic_uuid("maintenance_type", "repair"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            code="repair",
            name="Текущий ремонт",
            active=True,
            default_interval_days=None,
        ),
    )
    maint_by_code = {item.code: item for item in maintenance_types}

    contractors = (
        ContractorRecord(
            id=deterministic_uuid("contractor", "energoservice"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            name="ООО «Демо-ЭнергоСервис»",
            contact_label="Демо-контакт 01",
        ),
        ContractorRecord(
            id=deterministic_uuid("contractor", "teplomontazh"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            name="ООО «Демо-ТеплоМонтаж»",
            contact_label="Демо-контакт 02",
        ),
        ContractorRecord(
            id=deterministic_uuid("contractor", "cleaning"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            name="ООО «Демо-Клининг»",
            contact_label="Демо-контакт 03",
        ),
    )

    tver_primary_branch_id = deterministic_uuid("branch", "tver-city:0")
    demo_employee = UserRecord(
        id=deterministic_uuid("user", "demo-employee-01"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-сотрудник 01",
        role_code=RoleCode.EMPLOYEE,
        branch_ids=(tver_primary_branch_id,),
        region_ids=(),
        active=True,
    )
    demo_manager = UserRecord(
        id=deterministic_uuid("user", "demo-manager-01"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-руководитель 01",
        role_code=RoleCode.MANAGER,
        branch_ids=(),
        region_ids=(),
        active=True,
    )
    demo_maint_west = UserRecord(
        id=deterministic_uuid("user", "demo-maintenance-01"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-эксплуатация 01",
        role_code=RoleCode.MAINTENANCE,
        branch_ids=(),
        region_ids=(region_by_code["tver"].id, region_by_code["pskov"].id),
        active=True,
    )
    demo_maint_east = UserRecord(
        id=deterministic_uuid("user", "demo-maintenance-02"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-эксплуатация 02",
        role_code=RoleCode.MAINTENANCE,
        branch_ids=(),
        region_ids=(region_by_code["smolensk"].id, region_by_code["yaroslavl"].id),
        active=True,
    )
    demo_regional = UserRecord(
        id=deterministic_uuid("user", "demo-regional-01"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-регменеджер 01",
        role_code=RoleCode.REGIONAL_MANAGER,
        branch_ids=(),
        region_ids=(region_by_code["tver"].id, region_by_code["pskov"].id),
        active=True,
    )
    demo_admin = UserRecord(
        id=deterministic_uuid("user", "demo-admin-01"),
        version=1,
        created_at=clock_now,
        updated_at=clock_now,
        archived_at=None,
        display_name="Демо-администратор 01",
        role_code=RoleCode.ADMIN,
        branch_ids=(),
        region_ids=(),
        active=True,
    )
    users = (
        demo_employee,
        demo_manager,
        demo_maint_west,
        demo_maint_east,
        demo_regional,
        demo_admin,
    )

    region_base_zip = {code: base_zip for code, _, base_zip in region_specs}
    region_seq = {code: 0 for code, _, _ in region_specs}

    branches_list: list[BranchRecord] = []
    branch_meta: dict[UUID, tuple[str, int, bool]] = {}

    for reg_code, city_code, city_name in settlement_specs:
        settlement = settlement_by_code[city_code]
        responsible = demo_maint_west.id if reg_code in ("tver", "pskov") else demo_maint_east.id
        for local_idx in range(8):
            region_seq[reg_code] += 1
            postal_code = str(region_base_zip[reg_code] + region_seq[reg_code])
            branch_id = deterministic_uuid("branch", f"{city_code}:{local_idx}")
            is_main_cohort = local_idx < 6
            is_insufficient_cohort = city_code == "vyazma" and local_idx == 7

            if city_code == "tver-city" and local_idx == 0:
                area = Decimal("140")
            elif city_code == "tver-city" and local_idx == 1:
                area = Decimal("120")
            elif city_code == "tver-city" and local_idx == 2:
                area = Decimal("150")
            elif city_code == "tver-city" and local_idx == 3:
                area = Decimal("200")
            elif city_code == "tver-city" and local_idx == 4:
                area = Decimal("160")
            elif city_code == "tver-city" and local_idx == 5:
                area = Decimal("180")
            elif is_main_cohort:
                area = Decimal(str(rng.randrange(110, 240, 10)))
            elif is_insufficient_cohort:
                area = Decimal("320")
            else:
                area = Decimal(str(rng.randrange(260, 400, 10)))

            if is_main_cohort:
                branch_type_id = branch_type_by_code["urban"].id
                heating_kind = HeatingKind.CENTRAL
                weekly_hours = Decimal("40")
                schedule = build_schedule(5)
                floors = 1 if area < Decimal("180") else 2
            elif is_insufficient_cohort:
                branch_type_id = branch_type_by_code["hub"].id
                heating_kind = HeatingKind.ELECTRIC
                weekly_hours = Decimal("48")
                schedule = build_schedule(6)
                floors = 2
            else:
                branch_type_id = branch_type_by_code["rural"].id
                heating_kind = HeatingKind.GAS
                weekly_hours = Decimal("48")
                schedule = build_schedule(6)
                floors = 2

            resp_ids = (
                (demo_employee.id, responsible)
                if branch_id == tver_primary_branch_id
                else (responsible,)
            )
            street_num = region_seq[reg_code]
            address_text = f"{city_name}, ул. Демонстрационная, д. {street_num} (вымышленный адрес)"
            branches_list.append(
                BranchRecord(
                    id=branch_id,
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    postal_code=postal_code,
                    settlement_id=settlement.id,
                    branch_type_id=branch_type_id,
                    address=address_text,
                    area_m2=area,
                    floors=floors,
                    weekly_open_hours=weekly_hours,
                    timezone=DEFAULT_TIMEZONE,
                    schedule=schedule,
                    responsible_user_ids=resp_ids,
                    heating_kind=heating_kind,
                    photo_ids=(),
                )
            )
            branch_meta[branch_id] = (city_code, local_idx, is_main_cohort)

    branches = tuple(branches_list)

    equipment_list: list[EquipmentRecord] = []
    panel_by_branch: dict[UUID, UUID] = {}
    for branch in branches:
        lighting_id = deterministic_uuid("equipment", f"{branch.id}:lighting")
        panel_id = deterministic_uuid("equipment", f"{branch.id}:panel")
        panel_by_branch[branch.id] = panel_id
        equipment_list.append(
            EquipmentRecord(
                id=lighting_id,
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                branch_id=branch.id,
                name="Светодиодное освещение зала",
                equipment_type_id=eq_type_by_code["lighting"].id,
                serial_number=f"LGT-{branch.postal_code}",
                installed_on=date(2024, 5, 1),
            )
        )
        equipment_list.append(
            EquipmentRecord(
                id=panel_id,
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                branch_id=branch.id,
                name="Щит учёта и распределения",
                equipment_type_id=eq_type_by_code["meter_panel"].id,
                serial_number=f"PNL-{branch.postal_code}",
                installed_on=date(2024, 5, 1),
            )
        )
        if branch.heating_kind == HeatingKind.GAS:
            equipment_list.append(
                EquipmentRecord(
                    id=deterministic_uuid("equipment", f"{branch.id}:boiler"),
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    branch_id=branch.id,
                    name="Газовый котёл отопления",
                    equipment_type_id=eq_type_by_code["boiler"].id,
                    serial_number=f"BLR-{branch.postal_code}",
                    installed_on=date(2024, 6, 1),
                )
            )

    visitors_list: list[VisitorRecord] = []
    visitors_lookup: dict[tuple[UUID, str], int] = {}
    for branch in branches:
        city_code, local_idx, _ = branch_meta[branch.id]
        base_visitors = rng.randrange(1000, 3200, 100)
        for month_idx, month in enumerate(SEED_MONTHS):
            if city_code == "pskov-city" and month_idx == 11:
                count = 2000
            elif city_code == "smolensk-city" and local_idx == 0 and month_idx == 11:
                count = 0
            else:
                count = max(600, min(4000, base_visitors + rng.randint(-2, 2) * 100))
            visitors_lookup[(branch.id, month)] = count
            visitors_list.append(
                VisitorRecord(
                    id=deterministic_uuid("visitor", f"{branch.id}:{month}"),
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    branch_id=branch.id,
                    month=month,
                    visitors=count,
                )
            )

    meters_list: list[MeterRecord] = []
    readings_list: list[ReadingRecord] = []
    tariffs_list: list[TariffRecord] = []

    scenario_ids: dict[str, str] = {}

    for branch in branches:
        city_code, local_idx, is_main_cohort = branch_meta[branch.id]
        resource_codes = ["electricity", "heat", "water"]
        if branch.heating_kind == HeatingKind.GAS:
            resource_codes.append("gas")
        if city_code == "ostrov" and local_idx == 6:
            resource_codes.append("solid_fuel")

        for res_code in resource_codes:
            res_type = res_by_code[res_code]
            is_tariff_change = (
                city_code == "tver-city" and local_idx == 4 and res_code == "electricity"
            )
            is_replacement = (
                city_code == "tver-city" and local_idx == 5 and res_code == "electricity"
            )
            is_missing_boundary = (
                city_code == "rzhev" and local_idx == 0 and res_code == "electricity"
            )
            is_estimated = city_code == "ostrov" and local_idx == 0 and res_code == "electricity"
            is_elec_spike = (
                city_code == "tver-city" and local_idx == 3 and res_code == "electricity"
            )
            is_water_leak = city_code == "pskov-city" and local_idx == 3 and res_code == "water"
            is_tie_first = city_code == "tver-city" and local_idx == 1 and res_code == "electricity"
            is_tie_second = (
                city_code == "tver-city" and local_idx == 2 and res_code == "electricity"
            )

            if is_tariff_change:
                scenario_ids["tariff_change"] = str(branch.id)
                tariffs_list.append(
                    TariffRecord(
                        id=deterministic_uuid("tariff", f"{branch.id}:{res_code}:1"),
                        version=1,
                        created_at=clock_now,
                        updated_at=clock_now,
                        archived_at=None,
                        branch_id=branch.id,
                        resource_type_id=res_type.id,
                        valid_from=boundaries[0],
                        valid_to=mid_october_utc,
                        price_per_unit=Decimal("5.50"),
                        currency="RUB",
                    )
                )
                tariffs_list.append(
                    TariffRecord(
                        id=deterministic_uuid("tariff", f"{branch.id}:{res_code}:2"),
                        version=1,
                        created_at=clock_now,
                        updated_at=clock_now,
                        archived_at=None,
                        branch_id=branch.id,
                        resource_type_id=res_type.id,
                        valid_from=mid_october_utc,
                        valid_to=None,
                        price_per_unit=Decimal("6.50"),
                        currency="RUB",
                    )
                )
            else:
                default_price = {
                    "electricity": Decimal("6.00"),
                    "heat": Decimal("2400.00"),
                    "water": Decimal("45.00"),
                    "gas": Decimal("7.50"),
                    "solid_fuel": Decimal("8500.00"),
                }[res_code]
                tariffs_list.append(
                    TariffRecord(
                        id=deterministic_uuid("tariff", f"{branch.id}:{res_code}:0"),
                        version=1,
                        created_at=clock_now,
                        updated_at=clock_now,
                        archived_at=None,
                        branch_id=branch.id,
                        resource_type_id=res_type.id,
                        valid_from=boundaries[0],
                        valid_to=None,
                        price_per_unit=default_price,
                        currency="RUB",
                    )
                )

            primary_meter_id = deterministic_uuid("meter", f"{branch.id}:{res_code}:0")
            initial_val = Decimal("1000")
            primary_meter = MeterRecord(
                id=primary_meter_id,
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                branch_id=branch.id,
                resource_type_id=res_type.id,
                serial_number=f"M-{branch.postal_code}-{res_code[:2].upper()}-1",
                multiplier=Decimal("1"),
                installed_at=boundaries[0],
                retired_at=mid_october_utc if is_replacement else None,
                initial_value=initial_val,
                replacement_of_id=None,
                equipment_id=panel_by_branch[branch.id] if res_code == "electricity" else None,
            )
            meters_list.append(primary_meter)

            new_meter: MeterRecord | None = None
            if is_replacement:
                new_meter_id = deterministic_uuid("meter", f"{branch.id}:{res_code}:1")
                new_meter = MeterRecord(
                    id=new_meter_id,
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    branch_id=branch.id,
                    resource_type_id=res_type.id,
                    serial_number=f"M-{branch.postal_code}-{res_code[:2].upper()}-2",
                    multiplier=Decimal("1"),
                    installed_at=mid_october_utc,
                    retired_at=None,
                    initial_value=Decimal("0"),
                    replacement_of_id=primary_meter_id,
                    equipment_id=panel_by_branch[branch.id],
                )
                meters_list.append(new_meter)
                scenario_ids["replacement_meter"] = str(new_meter_id)

            monthly_quantities: list[Decimal] = []
            for month_idx, month in enumerate(SEED_MONTHS):
                vis = visitors_lookup[(branch.id, month)]
                if res_code == "electricity":
                    if month_idx == 11 and city_code == "tver-city":
                        qty_by_idx = {
                            0: Decimal("9.5") * branch.area_m2,
                            1: Decimal("10") * branch.area_m2,
                            2: Decimal("10") * branch.area_m2,
                            3: Decimal("15") * branch.area_m2,
                            4: Decimal("9.5") * branch.area_m2,
                            5: Decimal("10.5") * branch.area_m2,
                        }
                        qty = qty_by_idx.get(local_idx, Decimal("12") * branch.area_m2)
                    else:
                        rate = Decimal(str(rng.randrange(90, 120, 5))) / Decimal("10")
                        qty = (rate * branch.area_m2).quantize(Decimal("0.01"))
                elif res_code == "heat":
                    factor = HEAT_SEASONAL_FACTORS[month_idx]
                    base_heat = Decimal("0.10") + Decimal(str(rng.randint(0, 3))) * Decimal("0.01")
                    qty = (base_heat * factor * branch.area_m2).quantize(Decimal("0.001"))
                elif res_code == "water":
                    if month_idx == 11 and city_code == "pskov-city":
                        if is_water_leak:
                            qty = Decimal("0.048") * Decimal(vis)
                        elif is_main_cohort:
                            qty = Decimal("0.030") * Decimal(vis)
                        else:
                            qty = Decimal("0.035") * Decimal(vis)
                    elif vis == 0:
                        qty = Decimal("5")
                    else:
                        rate = Decimal(str(rng.randrange(25, 36, 5))) / Decimal("1000")
                        qty = (rate * Decimal(vis)).quantize(Decimal("0.001"))
                elif res_code == "gas":
                    factor = HEAT_SEASONAL_FACTORS[month_idx]
                    qty = (Decimal("2.0") * factor * branch.area_m2).quantize(Decimal("0.01"))
                else:
                    qty = (Decimal("1.5") * HEAT_SEASONAL_FACTORS[month_idx]).quantize(
                        Decimal("0.01")
                    )
                monthly_quantities.append(qty)

            if is_elec_spike:
                scenario_ids["electricity_spike"] = str(branch.id)
            if is_water_leak:
                scenario_ids["water_leak"] = str(branch.id)
            if is_tie_first:
                scenario_ids["tie_scores"] = str(branch.id)
            if is_tie_second and "tie_scores_peer" not in scenario_ids:
                scenario_ids["tie_scores_peer"] = str(branch.id)
            if is_missing_boundary:
                scenario_ids["missing_boundary"] = str(branch.id)
            if is_estimated:
                scenario_ids["estimated_reading"] = str(branch.id)
            if city_code == "smolensk-city" and local_idx == 0 and res_code == "water":
                scenario_ids["zero_visitors"] = str(branch.id)
            if city_code == "vyazma" and local_idx == 7 and res_code == "electricity":
                scenario_ids["insufficient_cohort"] = str(branch.id)

            running_value = initial_val
            readings_list.append(
                ReadingRecord(
                    id=deterministic_uuid("reading", f"{primary_meter_id}:0"),
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    meter_id=primary_meter_id,
                    measured_at=boundaries[0],
                    value=running_value,
                    source=ReadingSource.SEED,
                    quality=ReadingQuality.ACTUAL,
                )
            )

            for month_idx, qty in enumerate(monthly_quantities):
                is_last_month = month_idx == len(monthly_quantities) - 1
                if is_last_month and is_tariff_change:
                    half_qty = (qty / Decimal("2")).quantize(Decimal("0.01"))
                    second_qty = qty - half_qty
                    running_value += half_qty
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{primary_meter_id}:mid_oct"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=primary_meter_id,
                            measured_at=mid_october_utc,
                            value=running_value,
                            source=ReadingSource.SEED,
                            quality=ReadingQuality.ACTUAL,
                        )
                    )
                    running_value += second_qty
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{primary_meter_id}:{month_idx + 1}"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=primary_meter_id,
                            measured_at=boundaries[month_idx + 1],
                            value=running_value,
                            source=ReadingSource.SEED,
                            quality=ReadingQuality.ACTUAL,
                        )
                    )
                elif is_last_month and is_replacement and new_meter is not None:
                    first_part = Decimal("900")
                    second_part = qty - first_part
                    running_value += first_part
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{primary_meter_id}:retire"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=primary_meter_id,
                            measured_at=mid_october_utc,
                            value=running_value,
                            source=ReadingSource.SEED,
                            quality=ReadingQuality.ACTUAL,
                        )
                    )
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{new_meter.id}:init"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=new_meter.id,
                            measured_at=mid_october_utc,
                            value=Decimal("0"),
                            source=ReadingSource.SEED,
                            quality=ReadingQuality.ACTUAL,
                        )
                    )
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{new_meter.id}:oct_end"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=new_meter.id,
                            measured_at=boundaries[month_idx + 1],
                            value=second_part,
                            source=ReadingSource.SEED,
                            quality=ReadingQuality.ACTUAL,
                        )
                    )
                else:
                    running_value += qty
                    if is_last_month and is_missing_boundary:
                        continue
                    reading_quality = (
                        ReadingQuality.ESTIMATED
                        if (is_last_month and is_estimated)
                        else ReadingQuality.ACTUAL
                    )
                    readings_list.append(
                        ReadingRecord(
                            id=deterministic_uuid("reading", f"{primary_meter_id}:{month_idx + 1}"),
                            version=1,
                            created_at=clock_now,
                            updated_at=clock_now,
                            archived_at=None,
                            meter_id=primary_meter_id,
                            measured_at=boundaries[month_idx + 1],
                            value=running_value,
                            source=ReadingSource.SEED,
                            quality=reading_quality,
                        )
                    )

    custom_fields = (
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "branch:building_owner_note"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.BRANCH,
            key="building_owner_note",
            label="Примечание по помещению",
            value_type=CustomFieldValueType.TEXT,
            required=False,
            active=True,
        ),
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "branch:led_share_pct"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.BRANCH,
            key="led_share_pct",
            label="Доля светодиодного освещения, %",
            value_type=CustomFieldValueType.NUMBER,
            required=False,
            active=True,
        ),
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "branch:last_audit_date"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.BRANCH,
            key="last_audit_date",
            label="Дата последнего энергоосмотра",
            value_type=CustomFieldValueType.DATE,
            required=False,
            active=True,
        ),
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "branch:has_smart_thermostat"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.BRANCH,
            key="has_smart_thermostat",
            label="Установлен регулятор отопления",
            value_type=CustomFieldValueType.BOOLEAN,
            required=True,
            active=True,
        ),
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "equipment:power_rating_kw"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.EQUIPMENT,
            key="power_rating_kw",
            label="Номинальная мощность, кВт",
            value_type=CustomFieldValueType.NUMBER,
            required=False,
            active=True,
        ),
        CustomFieldRecord(
            id=deterministic_uuid("custom_field", "task:requires_shutdown"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            entity_type=CustomFieldEntityType.TASK,
            key="requires_shutdown",
            label="Требуется отключение питания",
            value_type=CustomFieldValueType.BOOLEAN,
            required=False,
            active=True,
        ),
    )

    custom_values_list: list[CustomFieldValueRecord] = []
    missing_required_branch_id = deterministic_uuid("branch", "rybinsk:0")
    scenario_ids["custom_required_field"] = str(missing_required_branch_id)
    for branch in branches:
        custom_values_list.append(
            CustomFieldValueRecord(
                id=deterministic_uuid("custom_value", f"{branch.id}:note"),
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                definition_id=custom_fields[0].id,
                entity_id=branch.id,
                value="Собственное/арендуемое демонстрационное помещение",
            )
        )
        custom_values_list.append(
            CustomFieldValueRecord(
                id=deterministic_uuid("custom_value", f"{branch.id}:led"),
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                definition_id=custom_fields[1].id,
                entity_id=branch.id,
                value="85",
            )
        )
        custom_values_list.append(
            CustomFieldValueRecord(
                id=deterministic_uuid("custom_value", f"{branch.id}:audit"),
                version=1,
                created_at=clock_now,
                updated_at=clock_now,
                archived_at=None,
                definition_id=custom_fields[2].id,
                entity_id=branch.id,
                value="2026-09-15",
            )
        )
        if branch.id != missing_required_branch_id:
            custom_values_list.append(
                CustomFieldValueRecord(
                    id=deterministic_uuid("custom_value", f"{branch.id}:thermostat"),
                    version=1,
                    created_at=clock_now,
                    updated_at=clock_now,
                    archived_at=None,
                    definition_id=custom_fields[3].id,
                    entity_id=branch.id,
                    value=True,
                )
            )

    custom_values_list.append(
        CustomFieldValueRecord(
            id=deterministic_uuid("custom_value", "equipment:0:power"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            definition_id=custom_fields[4].id,
            entity_id=equipment_list[0].id,
            value="2.4",
        )
    )

    tasks_list: list[TaskRecord] = []
    logs_list: list[MaintenanceLogRecord] = []

    overdue_verif_id = deterministic_uuid("task", "overdue_verification")
    scenario_ids["overdue_verification"] = str(overdue_verif_id)
    tasks_list.append(
        TaskRecord(
            id=overdue_verif_id,
            version=1,
            created_at=clock_now - timedelta(days=20),
            updated_at=clock_now - timedelta(days=20),
            archived_at=None,
            branch_id=tver_primary_branch_id,
            maintenance_type_id=maint_by_code["meter_verification"].id,
            title="Поверка счётчика электроэнергии (просрочена)",
            assigned_user_id=demo_maint_west.id,
            contractor_id=contractors[0].id,
            due_at=clock_now - timedelta(days=4),
            status=TaskStatus.PLANNED,
            recurrence_days=365,
            series_id=deterministic_uuid("task_series", "tver-verif"),
            occurrence_date=(clock_now - timedelta(days=4)).date(),
        )
    )

    overdue_maint_id = deterministic_uuid("task", "overdue_maintenance")
    scenario_ids["overdue_maintenance"] = str(overdue_maint_id)
    pskov_branch_0 = deterministic_uuid("branch", "pskov-city:0")
    tasks_list.append(
        TaskRecord(
            id=overdue_maint_id,
            version=1,
            created_at=clock_now - timedelta(days=15),
            updated_at=clock_now - timedelta(days=3),
            archived_at=None,
            branch_id=pskov_branch_0,
            maintenance_type_id=maint_by_code["inspection"].id,
            title="Осмотр теплового узла (просрочена)",
            assigned_user_id=demo_maint_west.id,
            contractor_id=contractors[1].id,
            due_at=clock_now - timedelta(days=2),
            status=TaskStatus.IN_PROGRESS,
            recurrence_days=90,
            series_id=deterministic_uuid("task_series", "pskov-inspection"),
            occurrence_date=(clock_now - timedelta(days=2)).date(),
        )
    )

    for idx, branch in enumerate(branches[:12]):
        assigned = (
            demo_maint_west.id
            if branch_meta[branch.id][0] in ("tver-city", "rzhev", "pskov-city", "ostrov")
            else demo_maint_east.id
        )
        planned_id = deterministic_uuid("task", f"planned:{branch.id}")
        due_future = clock_now + timedelta(days=3 + idx)
        tasks_list.append(
            TaskRecord(
                id=planned_id,
                version=1,
                created_at=clock_now - timedelta(days=5),
                updated_at=clock_now - timedelta(days=5),
                archived_at=None,
                branch_id=branch.id,
                maintenance_type_id=maint_by_code["cleaning"].id,
                title=f"Плановая уборка и контроль освещения ({branch.postal_code})",
                assigned_user_id=assigned,
                contractor_id=contractors[2].id,
                due_at=due_future,
                status=TaskStatus.PLANNED,
                recurrence_days=30,
                series_id=deterministic_uuid("task_series", f"clean:{branch.id}"),
                occurrence_date=due_future.date(),
            )
        )

        completed_id = deterministic_uuid("task", f"completed:{branch.id}")
        completed_due = clock_now - timedelta(days=30 + idx)
        tasks_list.append(
            TaskRecord(
                id=completed_id,
                version=1,
                created_at=completed_due - timedelta(days=10),
                updated_at=completed_due,
                archived_at=None,
                branch_id=branch.id,
                maintenance_type_id=maint_by_code["inspection"].id,
                title=f"Сезонный осмотр оборудования ({branch.postal_code})",
                assigned_user_id=assigned,
                contractor_id=contractors[0].id,
                due_at=completed_due,
                status=TaskStatus.COMPLETED,
                recurrence_days=None,
                series_id=None,
                occurrence_date=completed_due.date(),
            )
        )
        logs_list.append(
            MaintenanceLogRecord(
                id=deterministic_uuid("maintenance_log", f"completed:{branch.id}"),
                version=1,
                created_at=completed_due,
                updated_at=completed_due,
                archived_at=None,
                task_id=completed_id,
                performed_at=completed_due,
                author_user_id=assigned,
                note="Выполнен плановый осмотр узлов учёта и освещения.",
                outcome="Замечаний не выявлено",
            )
        )

    custom_values_list.append(
        CustomFieldValueRecord(
            id=deterministic_uuid("custom_value", "task:0:shutdown"),
            version=1,
            created_at=clock_now,
            updated_at=clock_now,
            archived_at=None,
            definition_id=custom_fields[5].id,
            entity_id=tasks_list[0].id,
            value=True,
        )
    )

    snapshot = ReadSnapshot(
        schema_version=1,
        revision=0,
        seed_version=SEED_VERSION,
        methodology_version=METHODOLOGY_VERSION,
        generated_at=clock_now,
        is_demo=True,
        roles=roles,
        users=users,
        regions=regions,
        settlements=settlements,
        branch_types=branch_types,
        equipment_types=equipment_types,
        resource_types=resource_types,
        maintenance_types=maintenance_types,
        contractors=contractors,
        branches=branches,
        equipment=tuple(equipment_list),
        meters=tuple(meters_list),
        meter_readings=tuple(readings_list),
        tariffs=tuple(tariffs_list),
        visitor_statistics=tuple(visitors_list),
        maintenance_tasks=tuple(tasks_list),
        maintenance_logs=tuple(logs_list),
        custom_field_definitions=custom_fields,
        custom_field_values=tuple(custom_values_list),
        notifications=(),
        audit_logs=(),
        sessions=(),
        import_previews=(),
        idempotency_records=(),
        media=(),
    )

    payload_hash = hashlib.sha256(encode_snapshot_bytes(snapshot)).hexdigest()
    manifest = SeedManifest(
        seed=seed,
        seed_version=SEED_VERSION,
        as_of=clock_now,
        snapshot_sha256=payload_hash,
        scenario_ids=scenario_ids,
        counts={
            "regions": len(regions),
            "settlements": len(settlements),
            "branches": len(branches),
            "months": len(SEED_MONTHS),
            "meters": len(meters_list),
            "meter_readings": len(readings_list),
            "tariffs": len(tariffs_list),
            "visitor_statistics": len(visitors_list),
            "maintenance_tasks": len(tasks_list),
            "maintenance_logs": len(logs_list),
            "custom_field_definitions": len(custom_fields),
            "custom_field_values": len(custom_values_list),
        },
    )
    return snapshot, manifest
