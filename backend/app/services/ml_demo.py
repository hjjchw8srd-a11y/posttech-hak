import csv
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from functools import lru_cache
from io import BytesIO, TextIOWrapper
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from app.domain.common import NotFoundError, ReadingSource, RoleCode, ValidationDomainError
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
    PeerLeaderboardDTO,
    PeerRankRowDTO,
    ResourceForecastDTO,
    ResourceForecastListDTO,
    SourceDataDTO,
    SourceHeatSummaryDTO,
    SourceReadingDTO,
    SourceTariffDTO,
)
from app.schemas.source_analytics import (
    SourceAnalyticsDTO,
    SourceAnalyticsQuery,
    TerritoryLevel,
    TerritoryPeerRowDTO,
    TerritoryPeersDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.forecasts import ForecastLookup, ForecastService
from app.services.resource_adapters import build_resource_registry
from app.services.source_analytics import SourceBranch, build_resource_analytics
from app.services.source_peers import DEMO_MONTH, peer_assessments, peer_coverage, uses_operations
from app.services.source_readings import dataset_with_readings, refreshed_history, save_reading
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


def month_period(month: str) -> tuple[date, date]:
    try:
        start = date.fromisoformat(f"{month}-01")
        return start, date(start.year + int(start.month == 12), start.month % 12 + 1, 1)
    except ValueError as exc:
        raise ValidationDomainError("INVALID_FORECAST_PERIOD", "Некорректный месяц.") from exc


@dataclass(frozen=True)
class PeerScores:
    branches: tuple[tuple[str, Decimal], ...]
    territories: dict[str, tuple[tuple[str, str, Decimal, int, int], ...]]


@lru_cache(maxsize=12)
def peer_scores(payload: bytes, month: str) -> PeerScores | None:
    from heat_leaderboard import leaderboard

    with ZipFile(BytesIO(payload)) as archive:
        try:
            scores = leaderboard(archive, month)
        except ValueError as exc:
            if str(exc) in {
                "The selected year needs prior years of history",
                "The selected month extends beyond the available readings",
            }:
                return None
            raise
        region_codes = {
            row["region_name"]: row["region_code"] for row in csv_rows(archive, "locations")
        }
    return PeerScores(
        branches=tuple(
            (source_id, Decimal(str(value)))
            for source_id, value in scores["branches"][["branch_id", "index"]]
            .dropna().itertuples(index=False)
        ),
        territories={
            level: tuple(
                (
                    region_codes[name] if level == "region" else str(key),
                    name, Decimal(str(value)), int(scored), int(registered),
                )
                for key, name, value, scored, registered in scores[table]
                .loc[lambda frame: frame["rank"].notna(), columns].itertuples(index=False)
            )
            for level, table, columns in (
                ("settlement", "locations", [
                    "location_id", "settlement_name", "excess_heat_pct",
                    "scored_branches", "registered_branches",
                ]),
                ("region", "regions", [
                    "region_code", "region_name", "excess_heat_pct",
                    "scored_branches", "registered_branches",
                ]),
            )
        },
    )


class MlDemoService:
    def __init__(
        self, uow: JsonUnitOfWork, bundle: Path, auth: AuthenticatedContext,
    ) -> None:
        self.snapshot = auth.snapshot
        dataset = self.snapshot.ml_dataset
        if dataset is None:
            raise NotFoundError("ML_DEMO_NOT_FOUND", "ML demo snapshot is unavailable.")
        self.dataset = dataset
        self._uow = uow
        self._bundle = bundle
        self._auth = auth
        self._effective_dataset = dataset_with_readings(dataset, self.snapshot.meter_readings)
        self._payload = public_archive(self._effective_dataset)
        self.has_operations = uses_operations(self._payload)
        with ZipFile(BytesIO(self._payload)) as archive:
            locations = {x["location_id"]: x for x in csv_rows(archive, "locations")}
            records = csv_rows(archive, "branches")
            meters = csv_rows(archive, "meters")
            contracts = csv_rows(archive, "contracts")
        self._heat_inapplicable = {
            row["branch_id"] for row in contracts
            if row["payment_scheme"] == "not_applicable_electric_only"
        }
        self._contracts = {row["contract_id"]: row for row in contracts}
        self._meters = defaultdict(list)
        for meter in meters:
            self._meters[meter["branch_id"]].append(meter)
        self._branches = {
            self._uuid("branch", row["branch_id"]): (row, locations[row["location_id"]])
            for row in records
        }
        self._visible = {
            key for key, (_, location) in self._branches.items()
            if auth.scope.is_global or key in auth.scope.allowed_branch_ids or (
                auth.scope.role_code in (RoleCode.REGIONAL_MANAGER, RoleCode.MAINTENANCE)
                and self._uuid("region", location["region_code"]) in auth.scope.allowed_region_ids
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
            placement_type=row["placement_type"] or None,
            build_year=int(row["build_year"]) if row["build_year"] else None,
            wall_material=row["wall_material"] or None,
            insulation_level=row["insulation_level"] or None,
            window_type=row["window_type"] or None,
            weather_automation=row["weather_automation"] or None,
            avg_ceiling_height_m=row["avg_ceiling_height_m"] or None,
            dataset_version="energy_v2" if "heated_volume_m3" in row else "energy_v1",
            energy_attributes={
                field: row.get(field) or None for field in [
                    "heated_volume_m3", "cooled_area_m2", "roof_material", "roof_insulated",
                    "floor_material", "floor_insulated", "insulation_material",
                    "has_vestibule", "vestibule_state", "vestibule_heated", "gate_count",
                    "gate_total_area_m2", "exterior_door_total_area_m2", "door_airtightness",
                    "window_airtightness", "facade_glazing_ratio", "last_overhaul_year",
                    "has_heat_curtain", "curtain_operational", "curtain_installed_power_kw",
                    "fuel_type", "boiler_count", "boiler_total_power_kw", "heater_units_count",
                    "dominant_emitter_type", "target_indoor_temp_c", "zonal_control_capable",
                    "hydraulic_balancing_present", "pipe_insulation_state",
                ] if field in row
            },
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
        *, branch_id: UUID | None = None, q: str | None = None,
    ) -> MlBranchListDTO:
        keys = self._in_scope(region_id, settlement_id)
        if branch_id is not None:
            keys = [key for key in keys if key == branch_id]
        if q and (needle := normalized_name(q)):
            keys = [
                key for key in keys if needle in normalized_name(" ".join((
                    self._branches[key][0]["branch_id"],
                    self._branches[key][0]["synthetic_address"],
                    self._branches[key][1]["settlement_name"],
                )))
            ]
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
            months=sorted(
                months, key=lambda month: (self.has_operations and month == DEMO_MONTH, month),
                reverse=True,
            ),
        )

    def _lookup(self, resource: Resource) -> ForecastLookup:
        try:
            bundle = self._bundle
            if "rooms.csv" in dict(self.dataset.row_counts):
                from app.services.heat_v2_adapter import DEFAULT_V2_BUNDLE

                bundle = DEFAULT_V2_BUNDLE
            adapters = build_resource_registry(bundle)
        except ImportError:
            return ForecastLookup("failed")
        lookup = ForecastService(self._uow, adapters).lookup(resource, self.snapshot)
        if (
            resource == "heat" and lookup.batch is not None
            and self._effective_dataset != self.dataset
        ):
            return refreshed_history(
                self._effective_dataset, bundle, lookup.batch.model_version,
            )
        return lookup

    def save_source_reading(self, branch_id, reading_id, body, request_id):
        self._require_branch(branch_id)
        return save_reading(
            self._uow, self._auth, (self._branches[branch_id][0]["branch_id"], branch_id),
            reading_id, body.value, body.version, request_id, ReadingSource(body.source),
        )

    def source_data(self, branch_id: UUID) -> SourceDataDTO:
        self._require_branch(branch_id)
        branch = self._branches[branch_id][0]["branch_id"]
        meter_ids = {row["meter_id"] for row in self._meters.get(branch, ())}
        contracts = {key: row["payment_scheme"] for key, row in self._contracts.items()
                     if row["branch_id"] == branch}
        with ZipFile(BytesIO(self._payload)) as archive:
            readings = [
                row for row in csv_rows(archive, "readings") if row["meter_id"] in meter_ids
            ]
            tariffs = [
                row for row in csv_rows(archive, "tariffs") if row["contract_id"] in contracts
            ]
        versions = {record.id: record.version for record in self.snapshot.meter_readings}
        return SourceDataDTO(
            branch_id=branch_id,
            readings=[SourceReadingDTO(
                id=self._uuid("reading", row["reading_id"]),
                meter_id=self._uuid("meter", row["meter_id"]),
                recorded_on=date.fromisoformat(row["reading_date"]),
                value=row["reading_gcal"] or None,
                status=row["reading_status"],
                version=versions.get(self._uuid("reading", row["reading_id"]), 0),
                unit="gcal",
            ) for row in sorted(readings, key=lambda item: item["reading_date"], reverse=True)],
            tariffs=[SourceTariffDTO(
                id=self._uuid("tariff", row["tariff_id"]),
                contract_id=self._uuid("contract", row["contract_id"]),
                valid_from=date.fromisoformat(row["valid_from"]),
                valid_to=date.fromisoformat(row["valid_to"]),
                payment_scheme=contracts[row["contract_id"]],
                variable_rate=variable if variable not in ("", "not_applicable") else None,
                variable_rate_status="not_applicable" if variable == "not_applicable" else (
                    "available" if variable else "missing"
                ),
                fixed_monthly=fixed if fixed not in ("", "not_applicable") else None,
                fixed_monthly_status="not_applicable" if fixed == "not_applicable" else (
                    "available" if fixed else "missing"
                ),
                currency="RUB",
            ) for row in sorted(tariffs, key=lambda item: item["valid_from"], reverse=True)
                for variable, fixed in [(
                    row["variable_tariff_rub_per_gcal"], row["fixed_part_rub_per_month"],
                )]],
        )

    def peers(
        self, resource: Resource, month: str, page: Page,
        region_id: UUID | None = None, settlement_id: UUID | None = None,
    ) -> PeerLeaderboardDTO:
        status: ForecastAvailability = "unsupported"
        result: list[PeerRankRowDTO] = []
        if resource == "heat":
            month_period(month)
            visible = {
                self._branches[key][0]["branch_id"]: key
                for key in self._in_scope(region_id, settlement_id)
            }
            if self.has_operations:
                scores = [
                    (source_id, Decimal(row.score))
                    for source_id, row in peer_assessments(self._payload, month).items()
                    if source_id in visible and row.score is not None
                ]
            else:
                result_scores = peer_scores(self._payload, month)
                scores = result_scores.branches if result_scores else ()
            ordered = sorted(
                (score, source_id) for source_id, score in scores if source_id in visible
            )
            previous = None
            rank = 0
            for position, (score, source_id) in enumerate(ordered, start=1):
                if previous != score:
                    rank, previous = position, score
                branch_id = visible[source_id]
                result.append(PeerRankRowDTO(
                    branch_id=branch_id,
                    source_branch_id=source_id,
                    settlement_name=self._branches[branch_id][1]["settlement_name"],
                    score=format(score, "f"),
                    rank=rank,
                ))
            status = "available" if result else "missing"
        return PeerLeaderboardDTO(
            month=month, resource=resource, status=status,
            items=page.items(result), total=len(result), limit=page.limit, offset=page.offset,
        )

    def territory_peers(
        self, resource: Resource, month: str, level: TerritoryLevel, page: Page,
        region_id: UUID | None, settlement_id: UUID | None,
    ) -> TerritoryPeersDTO:
        result: list[TerritoryPeerRowDTO] = []
        if resource == "heat":
            month_period(month)
            entity, field = (
                ("region", "region_code") if level == "region" else ("location", "location_id")
            )
            authorized = set(self._in_scope(region_id, settlement_id))
            if self.has_operations:
                assessments = peer_assessments(self._payload, month)
                by_territory = defaultdict(list)
                title = "region_name" if level == "region" else "settlement_name"
                for key in authorized:
                    row, location = self._branches[key]
                    if assessment := assessments.get(row["branch_id"]):
                        by_territory[(location[field], location[title])].append(assessment)
                candidates = [
                    (score, source_id, name, scored, len(rows))
                    for (source_id, name), rows in by_territory.items()
                    for score, scored in [peer_coverage(rows)]
                    if score is not None
                ]
            else:
                scores = peer_scores(self._payload, month)
                hidden = {
                    location[field] for key, (_, location) in self._branches.items()
                    if key not in authorized
                }
                candidates = [] if scores is None else [
                    (score, source_id, name, scored, registered)
                    for source_id, name, score, scored, registered in scores.territories[level]
                    if source_id not in hidden
                ]
            previous, rank = None, 0
            for position, (score, source_id, name, scored, registered) in enumerate(
                sorted(candidates), start=1,
            ):
                if previous != score:
                    rank, previous = position, score
                result.append(TerritoryPeerRowDTO(
                    id=self._uuid(entity, source_id), name=name, score=format(score, "f"),
                    rank=rank, scored_branches=scored, registered_branches=registered,
                ))
        return TerritoryPeersDTO(
            status="available" if result else ("missing" if resource == "heat" else "unsupported"),
            items=page.items(result), total=len(result), limit=page.limit, offset=page.offset,
        )

    def resource_analytics(self, query: SourceAnalyticsQuery) -> SourceAnalyticsDTO:
        if query.branch_id is not None:
            self._require_branch(query.branch_id)
        candidates = {}
        needle = normalized_name(query.q or "")
        for key in self._in_scope(query.region_id, query.settlement_id):
            if query.branch_id is not None and key != query.branch_id:
                continue
            row, loc = self._branches[key]
            if needle and needle not in normalized_name(" ".join((
                row["branch_id"], row["synthetic_address"], loc["settlement_name"],
            ))):
                continue
            candidates[row["branch_id"]] = SourceBranch(
                key, row["branch_id"], loc["settlement_name"], row["weather_automation"],
            )
        lookup = (
            ForecastLookup("unsupported") if query.resource != "heat"
            else ForecastLookup("missing") if self.has_operations
            else self._lookup(query.resource)
        )
        return build_resource_analytics(
            self._payload, candidates, query, lookup, self.has_operations,
        )

    def branch_peers(self, branch_id: UUID, month: str):
        self._require_branch(branch_id)
        month_period(month)
        if not self.has_operations:
            return None
        source_id = self._branches[branch_id][0]["branch_id"]
        return peer_assessments(self._payload, month).get(source_id)

    def source_report_readings(
        self, branches: list[MlBranchDTO], month: str,
    ) -> list[dict[str, str | None]]:
        meter_links = {
            meter.source_id: branch.source_id for branch in branches for meter in branch.meters
        }
        with ZipFile(BytesIO(self._payload)) as archive:
            return [
                {
                    "branch": meter_links[row["meter_id"]],
                    "meter": row["meter_id"],
                    "recorded_on": row["reading_date"],
                    "value": row["reading_gcal"] or None,
                    "status": row["reading_status"],
                }
                for row in csv_rows(archive, "readings")
                if row["meter_id"] in meter_links and row["reading_date"][:7] == month
            ]

    def heat_summary(self, resource: Resource, month: str) -> SourceHeatSummaryDTO:
        start, end = month_period(month)
        status: ForecastAvailability = "unsupported"
        actual: list[Decimal] = []
        forecasts: list[Decimal] = []
        costs: list[Decimal] = []
        if resource == "heat":
            lookup = self._lookup(resource)
            status = lookup.status
            if lookup.batch is not None:
                whole_month = [
                    row for row in lookup.batch.results if row.branch_id in self._visible
                    and row.period_start == start and row.period_end == end
                ]
                counts = Counter(row.branch_id for row in whole_month)
                for row in whole_month:
                    if (counts[row.branch_id] != 1 or row.forecast_status != "available"
                            or row.unit != "gcal" or row.actual is None or row.forecast is None):
                        continue
                    actual.append(row.actual)
                    forecasts.append(row.forecast)
                    if row.anomaly_status == "above_threshold" and row.excess_cost is not None:
                        costs.append(row.excess_cost)
                status = "available" if actual else "missing"
        return SourceHeatSummaryDTO(
            month=month, resource=resource, status=status,
            branch_count=len(actual) if actual else None,
            actual=format(sum(actual), "f") if actual else None,
            forecast=format(sum(forecasts), "f") if forecasts else None,
            known_excess_cost=format(sum(costs), "f") if costs else None,
        )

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
        start, end = month_period(month)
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
