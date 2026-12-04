from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from uuid import NAMESPACE_DNS, UUID, uuid5

from app.domain.calculations import (
    ResourceConsumptionRow,
    format_decimal_up_to_6,
    round_money,
)
from app.domain.common import (
    AnalyticKind,
    BranchRecord,
    BranchTypeRecord,
    HeatingKind,
    QualityStatus,
    ReadSnapshot,
    RegionRecord,
    SettlementRecord,
)

METHODOLOGY_VERSION = "1"
METHOD_NAME = "cohort_median_v1"
MIN_COHORT_GROUP_SIZE = 5
MIN_PEERS = 5
ANOMALY_THRESHOLD_PCT = Decimal("20")
STANDARD_ANALYTIC_KINDS = frozenset(
    {
        AnalyticKind.ELECTRICITY,
        AnalyticKind.HEAT,
        AnalyticKind.WATER,
        AnalyticKind.GAS,
    }
)
HEATING_LABELS = {
    HeatingKind.CENTRAL: "центральное отопление",
    HeatingKind.GAS: "газовое отопление",
    HeatingKind.ELECTRIC: "электроотопление",
    HeatingKind.OTHER: "прочее отопление",
}


@dataclass(frozen=True)
class CohortSignature:
    branch_type_id: UUID
    branch_type_name: str
    climate_zone: str
    heating_kind: HeatingKind
    weekly_open_hours: Decimal
    area_band: str

    def comparison_key(self) -> tuple[UUID, str, HeatingKind, Decimal, str]:
        return (
            self.branch_type_id,
            self.climate_zone,
            self.heating_kind,
            self.weekly_open_hours,
            self.area_band,
        )


@dataclass(frozen=True)
class PeerBaselineResult:
    expected: Decimal | None
    deviation_pct: Decimal | None
    is_anomaly: bool
    peer_count: int
    reason: str | None
    wider_area_band: bool = False


@dataclass(frozen=True)
class AnomalyCandidate:
    id: UUID
    anomaly_key: str
    branch_id: UUID
    resource_type_id: UUID
    resource_id: str
    resource_code: str
    analytic_kind: AnalyticKind
    month: str
    observed: Decimal
    expected: Decimal
    deviation_pct: Decimal
    potential_saving_rub: Decimal | None
    single_tariff_price: Decimal | None
    reason: str | None
    quality: QualityStatus
    source_revision: int
    problem: str
    hypothesis: str
    action: str
    formula: str
    assumptions: tuple[str, ...]


def compute_area_band(area_m2: Decimal) -> str | None:
    if area_m2 <= Decimal("0"):
        return None
    if area_m2 < Decimal("100"):
        return "(0,100)"
    if area_m2 < Decimal("250"):
        return "[100,250)"
    if area_m2 < Decimal("500"):
        return "[250,500)"
    return "[500,+inf)"


def build_branch_cohort(
    branch: BranchRecord,
    branch_types_by_id: dict[UUID, BranchTypeRecord],
    settlements_by_id: dict[UUID, SettlementRecord],
    regions_by_id: dict[UUID, RegionRecord],
) -> CohortSignature | None:
    band = compute_area_band(branch.area_m2)
    if band is None or branch.weekly_open_hours <= Decimal("0"):
        return None
    bt = branch_types_by_id.get(branch.branch_type_id)
    settlement = settlements_by_id.get(branch.settlement_id)
    if bt is None or settlement is None:
        return None
    region = regions_by_id.get(settlement.region_id)
    if region is None or not region.climate_zone.strip():
        return None
    return CohortSignature(
        branch_type_id=bt.id,
        branch_type_name=bt.name,
        climate_zone=region.climate_zone.strip(),
        heating_kind=branch.heating_kind,
        weekly_open_hours=branch.weekly_open_hours,
        area_band=band,
    )


def format_cohort_label(cohort: CohortSignature) -> str:
    heating_label = HEATING_LABELS.get(cohort.heating_kind, cohort.heating_kind.value)
    hours_label = format_decimal_up_to_6(cohort.weekly_open_hours)
    return (
        f"{cohort.branch_type_name} · {cohort.climate_zone} · "
        f"{heating_label} · {hours_label} ч/нед · {cohort.area_band} м²"
    )


def compute_median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    count = len(ordered)
    mid = count // 2
    if count % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / Decimal("2")


def row_eligibility_reason(
    row: ResourceConsumptionRow,
    branch: BranchRecord,
    cohort: CohortSignature | None,
    *,
    allow_custom: bool = False,
) -> str | None:
    if row.analytic_kind not in STANDARD_ANALYTIC_KINDS and not (
        allow_custom and row.analytic_kind == AnalyticKind.CUSTOM
    ):
        return "unsupported_resource"
    if branch.area_m2 <= Decimal("0"):
        return "zero_area"
    if cohort is None:
        return "missing_cohort_factors"
    if row.is_estimated:
        return "estimated_reading"
    if row.quantity is None:
        return row.reason or "missing_boundary_reading"
    if row.analytic_kind == AnalyticKind.WATER:
        if row.visitors is None:
            return "visitors_missing"
        if row.visitors <= 0:
            return "zero_visitors"
    return None


def row_unit_intensity(row: ResourceConsumptionRow, branch: BranchRecord) -> Decimal | None:
    if row.quantity is None or row.is_estimated:
        return None
    if row.analytic_kind == AnalyticKind.WATER:
        if row.visitors is None or row.visitors <= 0:
            return None
        return row.quantity / Decimal(row.visitors)
    if branch.area_m2 <= Decimal("0"):
        return None
    return row.quantity / branch.area_m2


def _branch_cohorts(
    snapshot: ReadSnapshot, branches: Iterable[BranchRecord],
) -> dict[UUID, CohortSignature | None]:
    branch_types_by_id = {bt.id: bt for bt in snapshot.branch_types}
    settlements_by_id = {s.id: s for s in snapshot.settlements}
    regions_by_id = {r.id: r for r in snapshot.regions}

    return {
        b.id: build_branch_cohort(b, branch_types_by_id, settlements_by_id, regions_by_id)
        for b in branches
        if b.archived_at is None
    }


def employee_peer_branch_ids(snapshot: ReadSnapshot, branch: BranchRecord) -> frozenset[UUID]:
    cohorts = _branch_cohorts(
        snapshot, (b for b in snapshot.branches if b.network_id == branch.network_id)
    )
    anchor = cohorts.get(branch.id)
    if anchor is None:
        return frozenset({branch.id})
    # Keep every area band so the existing wider-area fallback can select eligible peers.
    key = anchor.comparison_key()[:-1]
    return frozenset(
        bid for bid, cohort in cohorts.items() if cohort and cohort.comparison_key()[:-1] == key
    )


def compute_peer_baselines(
    rows: list[ResourceConsumptionRow],
    snapshot: ReadSnapshot,
    *,
    wider_area_for: UUID | None = None,
) -> dict[tuple[UUID, UUID], PeerBaselineResult]:
    branches_by_id = {b.id: b for b in snapshot.branches}
    row_branches = {row.branch_id for row in rows}
    cohorts_by_branch = _branch_cohorts(
        snapshot, (b for b in snapshot.branches if b.id in row_branches)
    )

    pool: dict[
        tuple[tuple[UUID, str, HeatingKind, Decimal, str], UUID], list[tuple[UUID, Decimal]]
    ] = {}
    eligibility_map: dict[
        tuple[UUID, UUID], tuple[str | None, CohortSignature | None, Decimal | None]
    ] = {}

    for row in rows:
        branch = branches_by_id.get(row.branch_id)
        if branch is None:
            continue
        cohort = cohorts_by_branch.get(branch.id)
        reason = row_eligibility_reason(row, branch, cohort)
        intensity = row_unit_intensity(row, branch) if reason is None else None
        eligibility_map[(row.branch_id, row.resource_type_id)] = (reason, cohort, intensity)
        if reason is None and cohort is not None and intensity is not None:
            key = (cohort.comparison_key(), row.resource_type_id)
            pool.setdefault(key, []).append((row.branch_id, intensity))

    results: dict[tuple[UUID, UUID], PeerBaselineResult] = {}
    for row in rows:
        branch = branches_by_id.get(row.branch_id)
        if branch is None:
            continue
        reason, cohort, _ = eligibility_map[(row.branch_id, row.resource_type_id)]
        if reason is not None or cohort is None or row.quantity is None:
            results[(row.branch_id, row.resource_type_id)] = PeerBaselineResult(
                expected=None,
                deviation_pct=None,
                is_anomaly=False,
                peer_count=0,
                reason=reason or "ineligible",
            )
            continue

        group_entries = pool.get((cohort.comparison_key(), row.resource_type_id), [])
        peer_values = [val for bid, val in group_entries if bid != row.branch_id]
        wider_area_band = False
        if row.branch_id == wider_area_for and len(peer_values) < MIN_PEERS:
            matching = cohort.comparison_key()[:-1]
            peer_values = [
                value
                for (key, resource_id), entries in pool.items()
                if key[:-1] == matching and resource_id == row.resource_type_id
                for branch_id, value in entries
                if branch_id != row.branch_id
                and branch.area_m2 / 2 <= branches_by_id[branch_id].area_m2 <= branch.area_m2 * 2
            ]
            wider_area_band = True
        if len(peer_values) < MIN_PEERS:
            results[(row.branch_id, row.resource_type_id)] = PeerBaselineResult(
                expected=None,
                deviation_pct=None,
                is_anomaly=False,
                peer_count=len(peer_values),
                reason="insufficient_peers",
            )
            continue

        median_intensity = compute_median(peer_values)
        scale_factor = (
            Decimal(row.visitors)
            if row.analytic_kind == AnalyticKind.WATER and row.visitors is not None
            else branch.area_m2
        )
        expected = median_intensity * scale_factor
        if expected <= Decimal("0"):
            results[(row.branch_id, row.resource_type_id)] = PeerBaselineResult(
                expected=None,
                deviation_pct=None,
                is_anomaly=False,
                peer_count=len(peer_values),
                reason="non_positive_expected",
            )
            continue

        diff = row.quantity - expected
        deviation_pct = (Decimal("100") * diff) / expected
        is_anomaly = (
            not wider_area_band and deviation_pct > ANOMALY_THRESHOLD_PCT and diff > Decimal("0")
        )
        results[(row.branch_id, row.resource_type_id)] = PeerBaselineResult(
            expected=expected,
            deviation_pct=deviation_pct,
            is_anomaly=is_anomaly,
            peer_count=len(peer_values),
            reason=None,
            wider_area_band=wider_area_band,
        )

    return results


def recommendation_copy(analytic_kind: AnalyticKind) -> tuple[str, str, str]:
    if analytic_kind == AnalyticKind.ELECTRICITY:
        return (
            "Повышенное удельное электропотребление на 1 м²",
            "Возможны перерасход освещения вне графика работы, неоптимальные режимы "
            "электрооборудования или фоновая нагрузка в нерабочие часы.",
            "Проверить график отключения освещения и силовых групп вне часов работы "
            "отделения, провести аудит фоновой нагрузки.",
        )
    if analytic_kind == AnalyticKind.HEAT:
        return (
            "Повышенный удельный расход тепловой энергии на 1 м²",
            "Возможны разбалансировка теплового узла, завышенная температура подачи "
            "или повышенные теплопотери через ограждающие конструкции.",
            "Проверить настройки автоматики теплового узла, график подачи теплоносителя "
            "и уплотнение входной группы и окон.",
        )
    if analytic_kind == AnalyticKind.WATER:
        return (
            "Повышенный удельный расход воды на одного посетителя",
            "Возможны скрытая утечка в санузлах, неисправность запорной арматуры "
            "или расхождение в учёте посетителей.",
            "Осмотреть сантехническую арматуру и трубопроводы на предмет утечек, "
            "сверить показания водосчётчика с журналом посещаемости.",
        )
    return (
        "Повышенный удельный расход газа на 1 м²",
        "Возможны неоптимальный режим работы котельного оборудования или повышенные теплопотери.",
        "Проверить настройки погодозависимой автоматики и режим работы газового котла.",
    )


def build_anomalies_and_recommendations(
    rows: list[ResourceConsumptionRow],
    baselines: dict[tuple[UUID, UUID], PeerBaselineResult],
    source_revision: int,
    *,
    allowed_branch_ids: set[UUID] | None = None,
) -> list[AnomalyCandidate]:
    candidates: list[AnomalyCandidate] = []
    for row in rows:
        if allowed_branch_ids is not None and row.branch_id not in allowed_branch_ids:
            continue
        baseline = baselines.get((row.branch_id, row.resource_type_id))
        if (
            baseline is None
            or not baseline.is_anomaly
            or baseline.expected is None
            or baseline.deviation_pct is None
            or row.quantity is None
        ):
            continue

        saving_qty = row.quantity - baseline.expected
        if row.single_tariff_price is not None:
            saving_rub: Decimal | None = round_money(saving_qty * row.single_tariff_price)
            rec_reason: str | None = None
            rec_quality = QualityStatus.COMPLETE
            formula = (
                "potential_saving_rub = round_half_up((observed - expected) * tariff_price, 2)"
            )
        else:
            saving_rub = None
            if (
                len(row.tariff_segments) > 1
                or row.reason == "tariff_boundary_reading_missing"
                or (row.cost_rub is not None and row.single_tariff_price is None)
            ):
                rec_reason = "variable_tariff_estimate_unavailable"
            else:
                rec_reason = row.reason or "tariff_gap"
            rec_quality = QualityStatus.PARTIAL
            formula = (
                "potential_saving_qty = observed - expected "
                "(денежная оценка недоступна при переменном или неполном тарифе)"
            )

        problem, hypothesis, action = recommendation_copy(row.analytic_kind)
        anomaly_key = f"{row.branch_id}:{row.resource_code}:{row.month}"
        anomaly_id = uuid5(NAMESPACE_DNS, f"postcode:anomaly:{anomaly_key}")
        assumptions = (
            f"Ожидаемый уровень рассчитан по медиане группы аналогов (≥{MIN_PEERS} объектов)",
            "Оценка экономии является верхней границей при снижении расхода до медианы группы",
            "Тариф и режим работы отделения принимаются неизменными; гипотеза требует проверки",
        )
        candidates.append(
            AnomalyCandidate(
                id=anomaly_id,
                anomaly_key=anomaly_key,
                branch_id=row.branch_id,
                resource_type_id=row.resource_type_id,
                resource_id=str(row.resource_type_id),
                resource_code=row.resource_code,
                analytic_kind=row.analytic_kind,
                month=row.month,
                observed=row.quantity,
                expected=baseline.expected,
                deviation_pct=baseline.deviation_pct,
                potential_saving_rub=saving_rub,
                single_tariff_price=row.single_tariff_price,
                reason=rec_reason,
                quality=rec_quality,
                source_revision=source_revision,
                problem=problem,
                hypothesis=hypothesis,
                action=action,
                formula=formula,
                assumptions=assumptions,
            )
        )
    return candidates
