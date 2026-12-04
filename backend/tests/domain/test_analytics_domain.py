from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.calculations import build_consumption_report, month_period_bounds_utc
from app.domain.common import (
    HeatingKind,
    MeterRecord,
    QualityStatus,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    ResourceTypeRecord,
    RoleCode,
    SessionRecord,
    TariffRecord,
    ValidationDomainError,
    VisitorRecord,
)
from app.domain.reporting import ReportQuery
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.services.analytics import AnalyticsService
from app.services.auth import AuthenticatedContext
from app.services.benefit import actual_branch_benefits
from app.services.leaderboard import AnalyticsReportingService
from app.services.recommendations import (
    build_anomalies_and_recommendations,
    compute_peer_baselines,
)

pytestmark = pytest.mark.domain

NOW = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))


class _StubUow:
    def __init__(self, snapshot: ReadSnapshot) -> None:
        self._snapshot = snapshot

    def read_snapshot(self) -> ReadSnapshot:
        return self._snapshot


def _dummy_session(user_id: UUID) -> SessionRecord:
    return SessionRecord(
        id=uuid4(),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
        token_hash="test-hash",
        user_id=user_id,
        expires_at=NOW + timedelta(hours=8),
        revoked_at=None,
    )


def _admin_scope() -> AccessScope:
    return AccessScope(
        user_id=uuid4(),
        role_code=RoleCode.NETWORK_OWNER,
        scope_revision=1,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )


def _synthetic_cohort_snapshot(
    branch_quantities: list[Decimal],
    *,
    month: str = "2026-10",
    area_m2: Decimal = Decimal("100"),
    two_tariffs_on_last: bool = False,
) -> tuple[ReadSnapshot, ResourceTypeRecord]:
    snap, _ = build_seed_snapshot()
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")
    base_branch = snap.branches[0]
    p_from, p_to = month_period_bounds_utc(month, "Europe/Moscow")
    mid = p_from + timedelta(days=15)

    branches = []
    meters = []
    readings = []
    tariffs = []
    visitors = []

    for idx, qty in enumerate(branch_quantities):
        b = replace(
            base_branch,
            id=uuid4(),
            postal_code=f"1790{idx:02d}",
            area_m2=area_m2,
            weekly_open_hours=Decimal("40"),
            heating_kind=HeatingKind.CENTRAL,
            archived_at=None,
        )
        m = MeterRecord(
            id=uuid4(),
            version=1,
            created_at=NOW,
            updated_at=NOW,
            archived_at=None,
            branch_id=b.id,
            resource_type_id=elec.id,
            serial_number=f"SYN-{idx}",
            multiplier=Decimal("1"),
            installed_at=p_from - timedelta(days=30),
            retired_at=None,
            initial_value=Decimal("0"),
            replacement_of_id=None,
            equipment_id=None,
        )
        branches.append(b)
        meters.append(m)
        readings.append(
            ReadingRecord(
                id=uuid4(),
                version=1,
                created_at=NOW,
                updated_at=NOW,
                archived_at=None,
                meter_id=m.id,
                measured_at=p_from,
                value=Decimal("0"),
                source=ReadingSource.MANUAL,
                quality=ReadingQuality.ACTUAL,
            )
        )
        if two_tariffs_on_last and idx == len(branch_quantities) - 1:
            half_qty = qty / Decimal("2")
            readings.append(
                ReadingRecord(
                    id=uuid4(),
                    version=1,
                    created_at=NOW,
                    updated_at=NOW,
                    archived_at=None,
                    meter_id=m.id,
                    measured_at=mid,
                    value=half_qty,
                    source=ReadingSource.MANUAL,
                    quality=ReadingQuality.ACTUAL,
                )
            )
            tariffs.append(
                TariffRecord(
                    id=uuid4(),
                    version=1,
                    created_at=NOW,
                    updated_at=NOW,
                    archived_at=None,
                    branch_id=b.id,
                    resource_type_id=elec.id,
                    valid_from=p_from - timedelta(days=30),
                    valid_to=mid,
                    price_per_unit=Decimal("5"),
                    currency="RUB",
                )
            )
            tariffs.append(
                TariffRecord(
                    id=uuid4(),
                    version=1,
                    created_at=NOW,
                    updated_at=NOW,
                    archived_at=None,
                    branch_id=b.id,
                    resource_type_id=elec.id,
                    valid_from=mid,
                    valid_to=None,
                    price_per_unit=Decimal("6"),
                    currency="RUB",
                )
            )
        else:
            tariffs.append(
                TariffRecord(
                    id=uuid4(),
                    version=1,
                    created_at=NOW,
                    updated_at=NOW,
                    archived_at=None,
                    branch_id=b.id,
                    resource_type_id=elec.id,
                    valid_from=p_from - timedelta(days=30),
                    valid_to=None,
                    price_per_unit=Decimal("6"),
                    currency="RUB",
                )
            )
        readings.append(
            ReadingRecord(
                id=uuid4(),
                version=1,
                created_at=NOW,
                updated_at=NOW,
                archived_at=None,
                meter_id=m.id,
                measured_at=p_to,
                value=qty,
                source=ReadingSource.MANUAL,
                quality=ReadingQuality.ACTUAL,
            )
        )
        visitors.append(
            VisitorRecord(
                id=uuid4(),
                version=1,
                created_at=NOW,
                updated_at=NOW,
                archived_at=None,
                branch_id=b.id,
                month=month,
                visitors=500,
            )
        )

    clean = replace(
        snap,
        branches=tuple(branches),
        meters=tuple(meters),
        meter_readings=tuple(readings),
        tariffs=tuple(tariffs),
        visitor_statistics=tuple(visitors),
    )
    return clean, elec


def test_peer_baseline_control_example_and_exact_20pct_boundary() -> None:
    snap, elec = _synthetic_cohort_snapshot(
        [
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1250"),
        ]
    )
    report = build_consumption_report(snap, _admin_scope(), month="2026-10")
    baselines = compute_peer_baselines(list(report.rows), snap)
    target_branch = snap.branches[-1]
    base = baselines[(target_branch.id, elec.id)]
    assert base.peer_count == 5
    assert base.expected == Decimal("1000")
    assert base.deviation_pct == Decimal("25")
    assert base.is_anomaly is True

    recs = build_anomalies_and_recommendations(list(report.rows), baselines, snap.revision)
    assert len(recs) == 1
    assert recs[0].branch_id == target_branch.id
    assert recs[0].potential_saving_rub == Decimal("1500.00")

    snap_20, elec_20 = _synthetic_cohort_snapshot(
        [
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1200"),
        ]
    )
    report_20 = build_consumption_report(snap_20, _admin_scope(), month="2026-10")
    baselines_20 = compute_peer_baselines(list(report_20.rows), snap_20)
    assert baselines_20[(snap_20.branches[-1].id, elec_20.id)].deviation_pct == Decimal("20")
    assert baselines_20[(snap_20.branches[-1].id, elec_20.id)].is_anomaly is False
    assert build_anomalies_and_recommendations(list(report_20.rows), baselines_20, 1) == []

    snap_few, elec_few = _synthetic_cohort_snapshot(
        [Decimal("1000"), Decimal("1000"), Decimal("1000"), Decimal("1000"), Decimal("1250")]
    )
    report_few = build_consumption_report(snap_few, _admin_scope(), month="2026-10")
    baselines_few = compute_peer_baselines(list(report_few.rows), snap_few)
    assert baselines_few[(snap_few.branches[-1].id, elec_few.id)].expected is None
    assert baselines_few[(snap_few.branches[-1].id, elec_few.id)].reason == "insufficient_peers"


def test_benefit_compares_two_heat_meters_below_the_anomaly_threshold() -> None:
    snap, resource = _synthetic_cohort_snapshot([Decimal("22"), Decimal("25")])
    heat = next(item for item in snap.resource_types if item.code == "heat")
    snap = replace(
        snap,
        meters=tuple(replace(meter, resource_type_id=heat.id) for meter in snap.meters),
        tariffs=tuple(
            replace(tariff, resource_type_id=heat.id, price_per_unit=Decimal("1000"))
            for tariff in snap.tariffs
            if tariff.resource_type_id == resource.id
        ),
    )
    admin = next(user for user in snap.users if user.role_code == RoleCode.NETWORK_OWNER)
    auth = AuthenticatedContext(
        user=admin,
        scope=_admin_scope(),
        session=_dummy_session(admin.id),
        snapshot=snap,
    )
    leader, target = snap.branches
    [estimate] = actual_branch_benefits(auth, target.id, "2026-10", 50, NOW)
    assert estimate.leader_label == leader.postal_code
    assert (estimate.quantity, estimate.expected, estimate.excess) == ("25", "22", "3")
    assert (estimate.amount_rub, estimate.saving_rub) == ("3000.00", "1500.00")
    assert estimate.peer_count == 1
    [leader_estimate] = actual_branch_benefits(auth, leader.id, "2026-10", 100, NOW)
    assert leader_estimate.amount_rub == "0.00"


def test_variable_tariff_anomaly_sets_saving_none_with_reason() -> None:
    snap, _ = _synthetic_cohort_snapshot(
        [
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1000"),
            Decimal("1400"),
        ],
        two_tariffs_on_last=True,
    )
    report = build_consumption_report(snap, _admin_scope(), month="2026-10")
    baselines = compute_peer_baselines(list(report.rows), snap)
    recs = build_anomalies_and_recommendations(list(report.rows), baselines, snap.revision)
    assert len(recs) == 1
    assert recs[0].potential_saving_rub is None
    assert recs[0].reason == "variable_tariff_estimate_unavailable"
    assert recs[0].quality == QualityStatus.PARTIAL


def test_seed_anomalies_deterministic_and_scope_isolation() -> None:
    snap, meta = build_seed_snapshot()
    report = build_consumption_report(snap, _admin_scope(), month="2026-10")
    baselines = compute_peer_baselines(list(report.rows), snap)
    recs_1 = build_anomalies_and_recommendations(list(report.rows), baselines, snap.revision)
    recs_2 = build_anomalies_and_recommendations(list(report.rows), baselines, snap.revision)
    assert recs_1 == recs_2
    by_branch = {(r.branch_id, r.resource_code): r for r in recs_1}
    spike_id = UUID(meta.scenario_ids["electricity_spike"])
    leak_id = UUID(meta.scenario_ids["water_leak"])
    assert (spike_id, "electricity") in by_branch
    assert by_branch[(spike_id, "electricity")].deviation_pct == Decimal("50")
    assert (leak_id, "water") in by_branch
    assert by_branch[(leak_id, "water")].deviation_pct == Decimal("60")

    emp_user = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE and u.branch_ids)
    emp_scope = AccessScope(
        user_id=emp_user.id,
        role_code=RoleCode.EMPLOYEE,
        scope_revision=1,
        is_global=False,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset({emp_user.branch_ids[0]}),
        primary_branch_id=emp_user.branch_ids[0],
    )
    emp_auth = AuthenticatedContext(
        user=emp_user,
        scope=emp_scope,
        session=_dummy_session(emp_user.id),
        snapshot=snap,
    )
    service = AnalyticsService(_StubUow(snap))
    emp_dash = service.get_dashboard(
        emp_auth,
        month="2026-10",
        branch_id=None,
        region_id=None,
        settlement_id=None,
        resource_id=None,
        now=NOW,
    )
    assert emp_dash.branch_count == 1
    assert emp_dash.anomalies_count == 0


def test_employee_baselines_match_full_network_without_billing_unrelated_branches(monkeypatch):
    snap, _ = build_seed_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE and u.branch_ids)
    scope = build_access_scope(employee, snap)
    branch = next(b for b in snap.branches if b.id == scope.primary_branch_id)
    network = frozenset(
        b.id for b in snap.branches if b.network_id == branch.network_id and b.archived_at is None
    )
    month = "2026-10"
    reference = build_consumption_report(
        snap, replace(scope, allowed_branch_ids=network), month=month
    )
    expected = compute_peer_baselines(list(reference.rows), snap, wider_area_for=branch.id)
    scopes = []

    def measured_report(snapshot, report_scope, **filters):
        scopes.append(report_scope.allowed_branch_ids)
        return build_consumption_report(snapshot, report_scope, **filters)

    monkeypatch.setattr("app.services.analytics.build_consumption_report", measured_report)
    result = AnalyticsService._evaluate_slice(
        snap, scope, month=month, branch_id=branch.id, region_id=None, settlement_id=None,
        resource_id=None,
    )
    assert result.filtered_branch_ids == {branch.id}
    assert result.baselines == {
        key: value for key, value in expected.items() if key[0] == branch.id
    }
    assert scopes and all(branch.id in ids and ids < network for ids in scopes)


def test_analytics_future_period_and_reporting_protocol() -> None:
    snap, _ = build_seed_snapshot()
    admin_user = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
    auth = AuthenticatedContext(
        user=admin_user,
        scope=_admin_scope(),
        session=_dummy_session(admin_user.id),
        snapshot=snap,
    )
    service = AnalyticsService(_StubUow(snap))

    with pytest.raises(ValidationDomainError) as exc_info:
        service.get_dashboard(
            auth,
            month="2026-12",
            branch_id=None,
            region_id=None,
            settlement_id=None,
            resource_id=None,
            now=NOW,
        )
    assert exc_info.value.code == "FUTURE_PERIOD"

    reporting = AnalyticsReportingService()
    table = reporting.build(
        "consumption",
        ReportQuery(month="2026-10", resource_id="electricity"),
        _admin_scope(),
        snap,
    )
    assert len(table.rows) == 64
    assert table.source_revision == snap.revision
    assert all(isinstance(col.key, str) for col in table.columns)
