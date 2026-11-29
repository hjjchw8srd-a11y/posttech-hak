from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.domain.access_scope import AccessScope
from app.domain.calculations import month_period_bounds_utc
from app.domain.common import (
    AnalyticKind,
    HeatingKind,
    MeterRecord,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    ResourceTypeRecord,
    RoleCode,
    TariffRecord,
    ValidationDomainError,
    VisitorRecord,
)
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.services.leaderboard import LeaderboardService
from app.services.recommendations import compute_area_band

pytestmark = pytest.mark.domain

NOW = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))


def test_custom_resource_ranks_actual_intensity_without_enabling_anomaly_models():
    snapshot, resource = _synthetic_board_snapshot([{"qty": str(100 + i)} for i in range(6)])
    custom = replace(resource, code="solid_fuel", analytic_kind=AnalyticKind.CUSTOM)
    snapshot = replace(
        snapshot,
        resource_types=tuple(
            custom if item.id == resource.id else item for item in snapshot.resource_types
        ),
    )
    result = LeaderboardService().build_from_snapshot(
        snapshot,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="solid_fuel",
        metric="intensity_area",
        cohort_branch_id=snapshot.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert len(result.rows) == 6
    assert Decimal(result.rows[0].score) == Decimal("1")


def _admin_scope(primary_branch_id: UUID | None = None) -> AccessScope:
    return AccessScope(
        user_id=uuid4(),
        role_code=RoleCode.NETWORK_OWNER,
        scope_revision=1,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=primary_branch_id,
    )


def _synthetic_board_snapshot(
    branch_specs: list[dict[str, object]],
    *,
    month: str = "2026-10",
    prev_year_specs: list[dict[str, object]] | None = None,
) -> tuple[ReadSnapshot, ResourceTypeRecord]:
    snap, _ = build_seed_snapshot()
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")
    base_branch = snap.branches[0]
    p_from, p_to = month_period_bounds_utc(month, "Europe/Moscow")
    py_from, py_to = month_period_bounds_utc(f"{int(month[:4]) - 1}{month[4:]}", "Europe/Moscow")

    branches = []
    meters = []
    readings = []
    tariffs = []
    visitors = []

    for idx, spec in enumerate(branch_specs):
        b_id = uuid4()
        b = replace(
            base_branch,
            id=b_id,
            postal_code=str(spec.get("postal_code", f"1780{idx:02d}")),
            area_m2=Decimal(str(spec.get("area_m2", "100"))),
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
            branch_id=b_id,
            resource_type_id=elec.id,
            serial_number=f"LB-{idx}",
            multiplier=Decimal("1"),
            installed_at=py_from - timedelta(days=30),
            retired_at=None,
            initial_value=Decimal("0"),
            replacement_of_id=None,
            equipment_id=None,
        )
        branches.append(b)
        meters.append(m)
        tariffs.append(
            TariffRecord(
                id=uuid4(),
                version=1,
                created_at=NOW,
                updated_at=NOW,
                archived_at=None,
                branch_id=b_id,
                resource_type_id=elec.id,
                valid_from=py_from - timedelta(days=30),
                valid_to=None,
                price_per_unit=Decimal("5"),
                currency="RUB",
            )
        )
        if not spec.get("missing_cur"):
            quality = (
                ReadingQuality.ESTIMATED if spec.get("estimated_cur") else ReadingQuality.ACTUAL
            )
            qty = Decimal(str(spec["qty"]))
            readings.extend(
                [
                    ReadingRecord(
                        id=uuid4(),
                        version=1,
                        created_at=NOW,
                        updated_at=NOW,
                        archived_at=None,
                        meter_id=m.id,
                        measured_at=p_from,
                        value=Decimal("1000"),
                        source=ReadingSource.MANUAL,
                        quality=ReadingQuality.ACTUAL,
                    ),
                    ReadingRecord(
                        id=uuid4(),
                        version=1,
                        created_at=NOW,
                        updated_at=NOW,
                        archived_at=None,
                        meter_id=m.id,
                        measured_at=p_to,
                        value=Decimal("1000") + qty,
                        source=ReadingSource.MANUAL,
                        quality=quality,
                    ),
                ]
            )
        visitors.append(
            VisitorRecord(
                id=uuid4(),
                version=1,
                created_at=NOW,
                updated_at=NOW,
                archived_at=None,
                branch_id=b_id,
                month=month,
                visitors=int(spec.get("visitors", 500)),
            )
        )

        if prev_year_specs is not None:
            py_spec = prev_year_specs[idx]
            if not py_spec.get("missing"):
                py_qty = Decimal(str(py_spec["qty"]))
                readings.extend(
                    [
                        ReadingRecord(
                            id=uuid4(),
                            version=1,
                            created_at=NOW,
                            updated_at=NOW,
                            archived_at=None,
                            meter_id=m.id,
                            measured_at=py_from,
                            value=Decimal("100"),
                            source=ReadingSource.MANUAL,
                            quality=ReadingQuality.ACTUAL,
                        ),
                        ReadingRecord(
                            id=uuid4(),
                            version=1,
                            created_at=NOW,
                            updated_at=NOW,
                            archived_at=None,
                            meter_id=m.id,
                            measured_at=py_to,
                            value=Decimal("100") + py_qty,
                            source=ReadingSource.MANUAL,
                            quality=ReadingQuality.ACTUAL,
                        ),
                    ]
                )
            if "visitors" in py_spec:
                visitors.append(
                    VisitorRecord(
                        id=uuid4(),
                        version=1,
                        created_at=NOW,
                        updated_at=NOW,
                        archived_at=None,
                        branch_id=b_id,
                        month=f"{int(month[:4]) - 1}{month[4:]}",
                        visitors=int(py_spec["visitors"]),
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


def test_area_band_and_metric_resource_mismatch() -> None:
    assert compute_area_band(Decimal("0")) is None
    assert compute_area_band(Decimal("99.99")) == "(0,100)"
    assert compute_area_band(Decimal("100")) == "[100,250)"
    assert compute_area_band(Decimal("250")) == "[250,500)"
    assert compute_area_band(Decimal("500")) == "[500,+inf)"

    snap, _ = build_seed_snapshot()
    service = LeaderboardService()
    cohort_id = snap.branches[0].id

    with pytest.raises(ValidationDomainError) as e1:
        service.build_from_snapshot(
            snap,
            _admin_scope(),
            user=None,
            level="country",
            month="2026-10",
            resource_id="water",
            metric="intensity_area",
            cohort_branch_id=cohort_id,
            region_id=None,
            settlement_id=None,
            direction="leaders",
            q=None,
            limit=20,
            offset=0,
            now=NOW,
        )
    assert e1.value.code == "METRIC_RESOURCE_MISMATCH"

    with pytest.raises(ValidationDomainError) as e2:
        service.build_from_snapshot(
            snap,
            _admin_scope(),
            user=None,
            level="country",
            month="2026-10",
            resource_id="electricity",
            metric="intensity_visitors",
            cohort_branch_id=cohort_id,
            region_id=None,
            settlement_id=None,
            direction="leaders",
            q=None,
            limit=20,
            offset=0,
            now=NOW,
        )
    assert e2.value.code == "METRIC_RESOURCE_MISMATCH"

    with pytest.raises(ValidationDomainError) as e3:
        service.build_from_snapshot(
            snap,
            _admin_scope(),
            user=None,
            level="country",
            month="2026-10",
            resource_id="solid_fuel",
            metric="deviation_pct",
            cohort_branch_id=cohort_id,
            region_id=None,
            settlement_id=None,
            direction="leaders",
            q=None,
            limit=20,
            offset=0,
            now=NOW,
        )
    assert e3.value.code == "METRIC_RESOURCE_MISMATCH"


def test_closed_period_check_and_group_thresholds() -> None:
    snap, _ = build_seed_snapshot()
    service = LeaderboardService()
    cohort_id = snap.branches[0].id

    for unclosed in ("2026-11", "2026-12"):
        with pytest.raises(ValidationDomainError) as exc:
            service.build_from_snapshot(
                snap,
                _admin_scope(),
                user=None,
                level="country",
                month=unclosed,
                resource_id="electricity",
                metric="intensity_area",
                cohort_branch_id=cohort_id,
                region_id=None,
                settlement_id=None,
                direction="leaders",
                q=None,
                limit=20,
                offset=0,
                now=NOW,
            )
        assert exc.value.code == "PERIOD_NOT_CLOSED"

    snap_4, _ = _synthetic_board_snapshot([{"qty": 1000} for _ in range(4)])
    board_4 = service.build_from_snapshot(
        snap_4,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap_4.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert board_4.status == "insufficient"
    assert board_4.rows == []
    assert board_4.eligible_count == 4

    snap_5, _ = _synthetic_board_snapshot([{"qty": 1000 + i * 10} for i in range(5)])
    board_5_int = service.build_from_snapshot(
        snap_5,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap_5.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert board_5_int.status == "complete"
    assert len(board_5_int.rows) == 5

    board_5_dev = service.build_from_snapshot(
        snap_5,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="deviation_pct",
        cohort_branch_id=snap_5.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert board_5_dev.status == "insufficient"
    assert board_5_dev.rows == []
    assert {r.code for r in board_5_dev.excluded_reasons} == {"insufficient_peers"}


def test_sequential_places_exact_decimal_attention_and_my_entry() -> None:
    specs = [
        {"postal_code": "178001", "qty": "900.000000"},
        {"postal_code": "178003", "qty": "1000.000000"},
        {"postal_code": "178002", "qty": "1000.000000"},
        {"postal_code": "178004", "qty": "1000.000001"},
        {"postal_code": "178005", "qty": "1000.000002"},
        {"postal_code": "178006", "qty": "1200.000000"},
        {"postal_code": "178007", "qty": "1500.000000"},
        {"postal_code": "178008", "qty": "0", "missing_cur": True},
        {"postal_code": "178009", "qty": "100", "estimated_cur": True},
    ]
    snap, _ = _synthetic_board_snapshot(specs)
    service = LeaderboardService()
    my_branch_id = snap.branches[6].id

    leaders = service.build_from_snapshot(
        snap,
        _admin_scope(primary_branch_id=my_branch_id),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=5,
        offset=0,
        now=NOW,
    )
    assert leaders.status == "complete"
    assert leaders.eligible_count == 7
    assert leaders.excluded_count == 2
    assert [(r.postal_code, r.rank) for r in leaders.rows] == [
        ("178001", 1),
        ("178002", 2),
        ("178003", 3),
        ("178004", 4),
        ("178005", 5),
    ]
    assert leaders.my_entry is not None
    assert leaders.my_entry.branch_id == my_branch_id
    assert leaders.my_entry.rank == 7
    assert leaders.my_entry_reason is None
    assert {r.code: r.count for r in leaders.excluded_reasons} == {
        "missing_boundary_reading": 1,
        "estimated_reading": 1,
    }

    attention = service.build_from_snapshot(
        snap,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="attention",
        q=None,
        limit=10,
        offset=0,
        now=NOW,
    )
    assert [(r.postal_code, r.rank) for r in attention.rows[:3]] == [
        ("178007", 7),
        ("178006", 6),
        ("178005", 5),
    ]


def test_history_comparison_and_reduction_pct_and_seed_scenarios() -> None:
    cur_specs = [{"qty": 900 + i * 50, "visitors": 500} for i in range(5)]
    prev_comparable = [{"qty": 1000 - i * 50, "visitors": 520} for i in range(5)]
    snap_ok, _ = _synthetic_board_snapshot(cur_specs, prev_year_specs=prev_comparable)
    service = LeaderboardService()

    board_int = service.build_from_snapshot(
        snap_ok,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap_ok.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=10,
        offset=0,
        now=NOW,
    )
    assert board_int.status == "complete"
    assert board_int.rows[0].rank == 1
    assert board_int.rows[0].previous_rank == 5
    assert board_int.rows[0].delta_rank == 4
    assert board_int.rows[0].history_reason is None

    board_red = service.build_from_snapshot(
        snap_ok,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="reduction_pct",
        cohort_branch_id=snap_ok.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=10,
        offset=0,
        now=NOW,
    )
    assert board_red.status == "complete"
    assert board_red.rows[0].rank == 1
    assert board_red.rows[0].score == "10"
    assert board_red.rows[0].history_reason == "not_comparable_history"

    prev_mismatch = [*prev_comparable[:-1], {"missing": True, "visitors": 520}]
    snap_diff, _ = _synthetic_board_snapshot(cur_specs, prev_year_specs=prev_mismatch)
    board_diff = service.build_from_snapshot(
        snap_diff,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=snap_diff.branches[0].id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=10,
        offset=0,
        now=NOW,
    )
    assert board_diff.status == "complete"
    assert all(row.previous_rank is None and row.delta_rank is None for row in board_diff.rows)
    assert all(row.history_reason == "not_comparable_history" for row in board_diff.rows)

    seed_snap, meta = build_seed_snapshot()
    insuf = service.build_from_snapshot(
        seed_snap,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=UUID(meta.scenario_ids["insufficient_cohort"]),
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert insuf.status == "insufficient"

    tie_id = UUID(meta.scenario_ids["tie_scores"])
    tie_peer_id = UUID(meta.scenario_ids["tie_scores_peer"])
    tie_branch = next(b for b in seed_snap.branches if b.id == tie_id)
    settlement = next(s for s in seed_snap.settlements if s.id == tie_branch.settlement_id)
    city_board_1 = service.build_from_snapshot(
        seed_snap,
        _admin_scope(),
        user=None,
        level="city",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=tie_id,
        region_id=settlement.region_id,
        settlement_id=settlement.id,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    city_board_2 = service.build_from_snapshot(
        seed_snap,
        _admin_scope(),
        user=None,
        level="city",
        month="2026-10",
        resource_id="electricity",
        metric="intensity_area",
        cohort_branch_id=tie_id,
        region_id=settlement.region_id,
        settlement_id=settlement.id,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert city_board_1 == city_board_2
    assert city_board_1.status == "complete"
    ranks_by_id = {r.branch_id: r.rank for r in city_board_1.rows}
    assert abs(ranks_by_id[tie_id] - ranks_by_id[tie_peer_id]) == 1
    assert [row.rank for row in city_board_1.rows] == list(range(1, len(city_board_1.rows) + 1))

    seed_reduction = service.build_from_snapshot(
        seed_snap,
        _admin_scope(),
        user=None,
        level="country",
        month="2026-10",
        resource_id="electricity",
        metric="reduction_pct",
        cohort_branch_id=tie_id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert seed_reduction.status == "insufficient"

    zero_vis_id = UUID(meta.scenario_ids["zero_visitors"])
    water_board = service.build_from_snapshot(
        seed_snap,
        _admin_scope(primary_branch_id=zero_vis_id),
        user=None,
        level="country",
        month="2026-10",
        resource_id="water",
        metric="intensity_visitors",
        cohort_branch_id=tie_id,
        region_id=None,
        settlement_id=None,
        direction="leaders",
        q=None,
        limit=20,
        offset=0,
        now=NOW,
    )
    assert water_board.status == "complete"
    assert all(r.branch_id != zero_vis_id for r in water_board.rows)
    assert water_board.my_entry is None
    assert water_board.my_entry_reason == "zero_visitors"
