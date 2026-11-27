import csv
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from io import BytesIO, TextIOWrapper
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from app.domain.common import NotFoundError, RoleCode, ValidationDomainError
from app.domain.forecasts import ForecastResult, Resource, source_uuid
from app.schemas.ml_demo import (
    ForecastAvailability,
    MlBranchDTO,
    MlBranchListDTO,
    MlLeaderboardDTO,
    MlMeterDTO,
    MlRankRowDTO,
    MlRegionOptionDTO,
    MlSettlementOptionDTO,
    ResourceForecastDTO,
    ResourceForecastListDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.forecasts import ForecastLookup, ForecastService
from app.services.resource_adapters import build_resource_registry
from app.storage.forecast_codec import PUBLIC_ROOT, public_archive
from app.storage.json_uow import JsonUnitOfWork


@dataclass(frozen=True)
class Page:
    limit: int
    offset: int

    def items[T](self, rows: list[T]) -> list[T]:
        return rows[self.offset : self.offset + self.limit]


def normalized_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def csv_rows(archive: ZipFile, table: str) -> list[dict[str, str]]:
    with archive.open(f"{PUBLIC_ROOT}{table}.csv") as stream:
        return list(csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline="")))


class MlDemoService:
    def __init__(self, uow: JsonUnitOfWork, bundle: Path, auth: AuthenticatedContext) -> None:
        self.snapshot = uow.read_snapshot()
        dataset = self.snapshot.ml_dataset
        if dataset is None:
            raise NotFoundError("ML_DEMO_NOT_FOUND", "ML demo snapshot is unavailable.")
        self.dataset = dataset
        self._uow = uow
        self._bundle = bundle
        self._payload = public_archive(dataset)
        with ZipFile(BytesIO(self._payload)) as archive:
            locations = {x["location_id"]: x for x in csv_rows(archive, "locations")}
            records = csv_rows(archive, "branches")
            meters = csv_rows(archive, "meters")
            contracts = csv_rows(archive, "contracts")
        self._heat_inapplicable = {
            row["branch_id"] for row in contracts
            if row["payment_scheme"] == "not_applicable_electric_only"
        }
        self._meters = defaultdict(list)
        for meter in meters:
            self._meters[meter["branch_id"]].append(meter)
        self._branches = {
            self._uuid("branch", row["branch_id"]): (row, locations[row["location_id"]])
            for row in records
        }
        source_regions = {row["region_code"]: normalized_name(row["region_name"])
                          for row in locations.values()}
        source_names = Counter(source_regions.values())
        native_names = Counter(normalized_name(row.name) for row in auth.snapshot.regions
                               if row.archived_at is None)
        visible_names = {
            name for row in auth.snapshot.regions
            if row.archived_at is None and row.id in auth.scope.allowed_region_ids
            and native_names[name := normalized_name(row.name)] == 1
            and source_names[name] == 1
        }
        self._visible = {
            key for key, (_, location) in self._branches.items()
            if auth.scope.is_global or key in auth.scope.allowed_branch_ids or (
                auth.scope.role_code in (RoleCode.REGIONAL_MANAGER, RoleCode.MAINTENANCE)
                and source_regions[location["region_code"]] in visible_names
            )
        }

    def _uuid(self, entity: str, key: str) -> UUID:
        return source_uuid(self.dataset.source_sha256, entity, key)

    def _require_branch(self, branch_id: UUID) -> None:
        if branch_id not in self._visible:
            raise NotFoundError("ML_BRANCH_NOT_FOUND", "Отделение ML-демо не найдено.")

    def _in_scope(self, region_id: UUID | None, settlement_id: UUID | None) -> list[UUID]:
        return [
            key for key, (_, location) in self._branches.items()
            if key in self._visible
            and (region_id is None or self._uuid("region", location["region_code"]) == region_id)
            and (settlement_id is None
                 or self._uuid("location", location["location_id"]) == settlement_id)
        ]

    def branch(self, branch_id: UUID) -> MlBranchDTO:
        self._require_branch(branch_id)
        row, location = self._branches[branch_id]
        return MlBranchDTO(
            id=branch_id,
            source_id=row["branch_id"],
            region_id=self._uuid("region", location["region_code"]),
            region_name=location["region_name"],
            settlement_id=self._uuid("location", location["location_id"]),
            settlement_name=location["settlement_name"],
            address=row["synthetic_address"],
            postal_code=None,
            timezone=None,
            area_m2=row["total_area_m2"] or None,
            heated_area_m2=row["heated_area_m2"] or None,
            floors=int(row["building_floors"]) if row["building_floors"] else None,
            weekly_schedule=row["weekly_schedule"] or None,
            object_type=row["object_type"] or None,
            heating_type=row["heating_type"] or None,
            meters=[
                MlMeterDTO(
                    id=self._uuid("meter", meter["meter_id"]),
                    source_id=meter["meter_id"],
                    resource_id=self._uuid("resource", "heat"),
                    unit=meter["unit"],
                    accounting_boundary=meter["accounting_boundary"],
                    meter_scope=meter["meter_scope"],
                    installed_before_2023=meter["installed_before_2023"] == "true",
                    installed_at=None,
                )
                for meter in self._meters.get(row["branch_id"], ())
            ],
        )

    def branches(
        self, region_id: UUID | None, settlement_id: UUID | None, page: Page,
    ) -> MlBranchListDTO:
        keys = self._in_scope(region_id, settlement_id)
        regions = {}
        settlements = {}
        for key in self._visible:
            location = self._branches[key][1]
            region = self._uuid("region", location["region_code"])
            settlement = self._uuid("location", location["location_id"])
            regions[region] = MlRegionOptionDTO(id=region, name=location["region_name"])
            settlements[settlement] = MlSettlementOptionDTO(
                id=settlement, name=location["settlement_name"], region_id=region,
            )
        months = {
            row.period_start.isoformat()[:7]
            for batch in self.snapshot.forecast_batches if batch.resource == "heat"
            for row in batch.results
            if row.branch_id in self._visible and row.period_start.day == 1
            and row.period_end.day == 1 and (row.period_end - row.period_start).days <= 31
        }
        return MlBranchListDTO(
            items=[self.branch(key) for key in page.items(keys)],
            total=len(keys), limit=page.limit, offset=page.offset,
            regions=sorted(regions.values(), key=lambda item: (item.name, item.id)),
            settlements=sorted(settlements.values(), key=lambda item: (item.name, item.id)),
            months=sorted(months, reverse=True),
        )

    def _lookup(self, resource: Resource) -> ForecastLookup:
        try:
            adapters = build_resource_registry(self._bundle)
        except ImportError:
            return ForecastLookup("failed")
        return ForecastService(self._uow, adapters).lookup(resource, self.snapshot)

    def _forecast_dtos(self, rows: list[ForecastResult]) -> list[ResourceForecastDTO]:
        if not rows:
            return []
        keys = {row.source_interval_id for row in rows}
        with ZipFile(BytesIO(self._payload)) as archive, archive.open(
            PUBLIC_ROOT + "heat_intervals.csv"
        ) as stream:
            meter_ids = {
                row["interval_id"]: self._uuid("meter", row["meter_id"])
                for row in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline=""))
                if row["interval_id"] in keys
            }
        result = []
        for row in rows:
            values = {field.name: getattr(row, field.name) for field in fields(row)}
            for key, value in values.items():
                if isinstance(value, Decimal):
                    values[key] = format(value, "f")
            result.append(ResourceForecastDTO(
                **values,
                meter_id=meter_ids[row.source_interval_id],
                resource_id=self._uuid("resource", row.resource),
                currency="RUB",
            ))
        return result

    def forecasts(
        self, branch_id: UUID, resource: Resource, start: date | None, end: date | None,
        page: Page,
    ) -> ResourceForecastListDTO:
        self._require_branch(branch_id)
        if start is not None and end is not None and start >= end:
            raise ValidationDomainError("INVALID_FORECAST_PERIOD", "Ожидался период from < to.")
        rows = []
        model_version = None
        source_branch = self._branches[branch_id][0]["branch_id"]
        if resource != "heat":
            status: ForecastAvailability = "unsupported"
        elif source_branch in self._heat_inapplicable:
            status = "not_applicable"
        else:
            read = self._lookup(resource)
            status = read.status
            if read.batch is not None:
                model_version = read.batch.model_version
                rows = sorted(
                    (row for row in read.batch.results if row.branch_id == branch_id
                     and (start is None or row.period_start >= start)
                     and (end is None or row.period_end <= end)),
                    key=lambda row: (row.period_start, row.period_end, row.source_interval_id),
                )
                statuses = {row.forecast_status for row in rows}
                status = next((
                    value for value in ("available", "insufficient_data", "not_applicable")
                    if value in statuses
                ), "missing")
        return ResourceForecastListDTO(
            branch_id=branch_id, resource=resource, resource_id=self._uuid("resource", resource),
            status=status, model_version=model_version, items=self._forecast_dtos(page.items(rows)),
            total=len(rows), limit=page.limit, offset=page.offset,
        )

    def leaderboard(
        self, resource: Resource, month: str, region_id: UUID | None,
        settlement_id: UUID | None, page: Page,
    ) -> MlLeaderboardDTO:
        try:
            start = date.fromisoformat(f"{month}-01")
            end = date(start.year + int(start.month == 12), start.month % 12 + 1, 1)
        except ValueError as exc:
            raise ValidationDomainError("INVALID_FORECAST_PERIOD", "Некорректный месяц.") from exc
        rank_rows: list[MlRankRowDTO] = []
        model_version = None
        status: ForecastAvailability = "unsupported"
        if resource == "heat":
            read = self._lookup(resource)
            status = read.status
            if read.batch is not None:
                model_version = read.batch.model_version
                candidates = set(self._in_scope(region_id, settlement_id))
                period_rows = [
                    row for row in read.batch.results
                    if row.branch_id in candidates and row.period_start == start
                    and row.period_end == end
                ]
                unique = Counter(row.branch_id for row in period_rows)
                scores = sorted(
                    ((row.excess_cost, row) for row in period_rows
                     if unique[row.branch_id] == 1 and row.forecast_status == "available"
                     and row.anomaly_status == "above_threshold" and row.unit == "gcal"
                     and row.excess_cost is not None and row.excess_cost > 0),
                    key=lambda entry: (-entry[0], str(entry[1].branch_id)),
                )
                previous = None
                rank = 0
                for position, (score, row) in enumerate(scores, start=1):
                    if score != previous:
                        rank, previous = position, score
                    branch, location = self._branches[row.branch_id]
                    rank_rows.append(MlRankRowDTO(
                        branch_id=row.branch_id, source_branch_id=branch["branch_id"],
                        settlement_name=location["settlement_name"], postal_code=None,
                        source_interval_id=row.source_interval_id,
                        score=format(score, "f"), rank=rank,
                    ))
                if not rank_rows:
                    status = "missing"
        return MlLeaderboardDTO(
            metric="ml_excess_cost", resource=resource,
            resource_id=self._uuid("resource", resource), period_start=start, period_end=end,
            currency="RUB", status=status, model_version=model_version,
            source_revision=self.snapshot.revision, items=page.items(rank_rows),
            total=len(rank_rows), limit=page.limit, offset=page.offset,
        )
