from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from uuid import UUID

from app.domain.calculations import build_consumption_report, parse_month_ym
from app.domain.common import AnalyticKind, BranchRecord, ResourceTypeRecord
from app.services.auth import AuthenticatedContext
from app.services.recommendations import MIN_PEERS, build_branch_cohort, compute_median
from app.storage.dataset_base import DatasetBase


@dataclass(frozen=True)
class ReceiptPeerEstimate:
    quantity: Decimal | None = None
    count: int = 0
    month: str | None = None
    relaxed: bool = False
    reason: str | None = None


def _heated_area(branch: BranchRecord, passport: dict) -> Decimal | None:
    if branch.heated_area_m2 is not None:
        return branch.heated_area_m2
    try:
        area = Decimal(passport.get("heated_area_m2") or "0")
    except InvalidOperation:
        return None
    return area if area.is_finite() and 0 < area <= branch.area_m2 else None


def estimate_receipt_from_peers(
    base: DatasetBase | None,
    auth: AuthenticatedContext,
    branch: BranchRecord,
    resource: ResourceTypeRecord,
    month: str,
) -> ReceiptPeerEstimate:
    snapshot = auth.snapshot
    water = resource.analytic_kind is AnalyticKind.WATER
    heating = resource.analytic_kind in (AnalyticKind.HEAT, AnalyticKind.GAS)
    if branch.network_id is None or not auth.scope.allows_branch_id(branch.id):
        return ReceiptPeerEstimate(reason="insufficient_peers")
    visitors_by_period = {
        (item.branch_id, item.month): item.visitors
        for item in snapshot.visitor_statistics
        if water and item.archived_at is None
    }
    scale = _heated_area(branch, {}) if heating else branch.area_m2
    if water:
        visitors = visitors_by_period.get((branch.id, month))
        if not visitors:
            return ReceiptPeerEstimate(
                reason="zero_visitors" if visitors == 0 else "visitors_missing"
            )
        scale = Decimal(visitors)
    if not scale:
        return ReceiptPeerEstimate(reason="missing_peer_passport")

    branch_types = {item.id: item for item in snapshot.branch_types}
    settlements = {item.id: item for item in snapshot.settlements}
    regions = {item.id: item for item in snapshot.regions}
    anchor = build_branch_cohort(branch, branch_types, settlements, regions)
    if anchor is None:
        return ReceiptPeerEstimate(reason="missing_peer_passport")
    eligible = {}
    for peer in snapshot.branches:
        if (
            peer.id == branch.id
            or peer.archived_at is not None
            or peer.network_id != branch.network_id
        ):
            continue
        if not branch.area_m2 / 2 <= peer.area_m2 <= branch.area_m2 * 2:
            continue
        if (
            not branch.weekly_open_hours * Decimal("0.8")
            <= peer.weekly_open_hours
            <= (branch.weekly_open_hours * Decimal("1.2"))
        ):
            continue
        group = build_branch_cohort(peer, branch_types, settlements, regions)
        if group is not None and group.comparison_key()[:3] == anchor.comparison_key()[:3]:
            eligible[peer.id] = (peer, group)
    if len(eligible) < MIN_PEERS:
        return ReceiptPeerEstimate(count=len(eligible), reason="insufficient_peers")

    passports = base.branch_passports(set(eligible)) if base is not None else {}
    strict = set()
    scales: dict[UUID, Decimal] = {}
    for peer_id, (peer, group) in eligible.items():
        passport = passports.get(peer_id, {})
        peer_scale = _heated_area(peer, passport) if heating else peer.area_m2
        if peer_scale is None:
            continue
        scales[peer_id] = peer_scale
        placement = peer.placement_type or passport.get("placement_type")
        if (
            group.comparison_key() == anchor.comparison_key()
            and placement == branch.placement_type
            and peer.floors == branch.floors
        ):
            strict.add(peer_id)
    if len(scales) < MIN_PEERS:
        return ReceiptPeerEstimate(count=len(scales), reason="insufficient_peers")

    year, calendar_month = parse_month_ym(month)
    scope = replace(auth.scope, is_global=False, allowed_branch_ids=frozenset(scales))
    candidates = {
        (receipt.branch_id, receipt.month): receipt.quantity
        for receipt in snapshot.monthly_receipts
        if receipt.branch_id in scales
        and receipt.resource_type_id == resource.id
        and receipt.archived_at is None
        and receipt.quantity is not None
    }
    best_count = 0
    for reference_year in range(year, max(0, year - 4), -1):
        period = f"{reference_year:04d}-{calendar_month:02d}"
        observed = {peer_id: value for (peer_id, m), value in candidates.items() if m == period}
        report = build_consumption_report(
            snapshot, scope, month=period, resource_id=str(resource.id)
        )
        for row in report.rows:
            if row.quantity is not None and not row.is_estimated:
                observed.setdefault(row.branch_id, row.quantity)
        intensities = {}
        for peer_id, quantity in observed.items():
            if water:
                count = visitors_by_period.get((peer_id, period))
                if not count:
                    continue
                denominator = Decimal(count)
            else:
                denominator = scales[peer_id]
            intensities[peer_id] = quantity / denominator
        matching = [value for peer_id, value in intensities.items() if peer_id in strict]
        relaxed = len(matching) < MIN_PEERS
        values = list(intensities.values()) if relaxed else matching
        best_count = max(best_count, len(values))
        if len(values) >= MIN_PEERS:
            return ReceiptPeerEstimate(compute_median(values) * scale, len(values), period, relaxed)
    return ReceiptPeerEstimate(count=best_count, reason="insufficient_peers")
