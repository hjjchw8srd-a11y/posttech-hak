import csv
from dataclasses import replace
from io import BytesIO, TextIOWrapper
from zipfile import ZipFile

from app.domain.common import (
    AnalyticKind,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    ResourceUnit,
    RoleCode,
    RoleRecord,
    SettlementRecord,
    UserRecord,
)
from app.domain.forecasts import source_uuid
from app.storage.forecast_codec import PUBLIC_ROOT, public_archive

ROLE_NAMES = {
    RoleCode.EMPLOYEE: "Сотрудник отделения",
    RoleCode.MANAGER: "Руководитель сети",
    RoleCode.MAINTENANCE: "Служба эксплуатации",
    RoleCode.REGIONAL_MANAGER: "Региональный менеджер",
    RoleCode.ADMIN: "Администратор",
}


def attach_demo_accounts(snapshot: ReadSnapshot) -> ReadSnapshot:
    dataset = snapshot.ml_dataset
    if dataset is None or snapshot.users:
        raise ValueError("Expected a new ML snapshot")
    with (
        ZipFile(BytesIO(public_archive(dataset))) as archive,
        archive.open(PUBLIC_ROOT + "locations.csv") as loc,
        archive.open(PUBLIC_ROOT + "branches.csv") as br,
    ):
        locations = list(csv.DictReader(TextIOWrapper(loc, encoding="utf-8", newline="")))
        assignments = {
            row["branch_id"]: row["location_id"]
            for row in csv.DictReader(TextIOWrapper(br, encoding="utf-8", newline=""))
        }
        complaint_table = PUBLIC_ROOT + "heat_quality_complaints.csv"
        operations = complaint_table in archive.namelist()
        complaints = set()
        if operations:
            with archive.open(complaint_table) as stream:
                complaints = {
                    row["branch_id"]
                    for row in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline=""))
                }
    by_location = {row["location_id"]: row for row in locations}
    regions = {}
    settlements = []

    def key(entity: str, source_id: str):
        return source_uuid(dataset.source_sha256, entity, source_id)

    stamp = (1, snapshot.generated_at, snapshot.generated_at, None)
    for row in locations:
        code = row["region_code"]
        region_id = key("region", code)
        regions[code] = RegionRecord(
            region_id, *stamp, row["region_name"], code, None,
        )
        settlements.append(SettlementRecord(
            key("location", row["location_id"]), *stamp,
            region_id, row["settlement_name"], row["location_id"],
        ))
    example = "OPS-0061" if operations else "OPS-1285"
    branch = example if example in assignments else min(assignments)
    employee_region = regions[by_location[assignments[branch]]["region_code"]].id
    maintenance_regions = tuple(sorted({
        regions[by_location[assignments[item]]["region_code"]].id for item in complaints | {branch}
    }))
    roles = tuple(
        RoleRecord(key("role", role), *stamp, role, name) for role, name in ROLE_NAMES.items()
    )
    users = tuple(
        UserRecord(
            key("user", role), *stamp, f"Демо: {name}", role,
            (key("branch", branch),) if role == RoleCode.EMPLOYEE else (),
            maintenance_regions if role == RoleCode.MAINTENANCE else (
                (employee_region,) if role == RoleCode.REGIONAL_MANAGER else ()
            ),
            True,
        ) for role, name in ROLE_NAMES.items()
    )
    resource_types = tuple(
        ResourceTypeRecord(key("resource", code), *stamp, code, label, unit, unit_label,
                           analytic_kind, True)
        for code, label, unit, unit_label, analytic_kind in (
            ("heat", "Тепло", ResourceUnit.GCAL, "Гкал", AnalyticKind.HEAT),
            ("electricity", "Электричество", ResourceUnit.KWH, "кВт·ч", AnalyticKind.ELECTRICITY),
            ("water", "Вода", ResourceUnit.M3, "м³", AnalyticKind.WATER),
            ("gas", "Газ", ResourceUnit.M3, "м³", AnalyticKind.GAS),
        )
    )
    return replace(
        snapshot, roles=roles, users=users, regions=tuple(regions.values()),
        settlements=tuple(settlements), resource_types=resource_types,
    )
